"""Durable two-file report publication with deterministic crash recovery.

The caller renders into its own staging directory, then passes both files to
:func:`publish`. This module copies the new pair and the previous pair into
``output_dir/.report-journal`` before persisting a PREPARED journal. Only then
are the stable root paths replaced, JSON first and HTML second.

A PREPARED transaction whose roots both match the recorded new SHA256 values is
committed. Every other PREPARED transaction is rolled back to the recorded old
pair. Thus a crash between the two replacements cannot silently leave a mixed
pair. COMMITTED and ROLLED_BACK are durable terminal states. Transaction copies
are never consumed by a swap, so failed recovery leaves both generations
available for diagnosis and another attempt.

File contents and journals are fsynced. Directory entries are fsynced on POSIX;
Windows normally cannot open directory handles, so directory fsync is explicitly
best-effort there. The existing output lease must serialize cooperating writers;
both public functions also acquire it reentrantly for standalone use.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import shutil
from contextlib import suppress
from pathlib import Path
from typing import Any
from uuid import uuid4

from driftdungeon.artifact_io import output_lease, same_file
from driftdungeon.errors import ReportError

_NAMES = ("report.json", "report.html")
_JOURNAL_NAME = "journal.json"
_JOURNAL_LIMIT = 1024 * 1024
_DIGEST = re.compile(r"[0-9a-f]{64}")
_GENERATION = re.compile(r"[0-9a-f]{32}")
_TERMINAL = re.compile(r"(?:committed|rolledback)-[0-9a-f]{32}")


def _crash_after(boundary: str | None, expected: str) -> None:
    """Private real-process test hook; never enabled by normal callers."""
    if boundary == expected:
        os._exit(90)


def _fsync_directory(path: Path) -> None:
    """Persist directory entries where the platform exposes directory fsync."""
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError:
        if os.name == "nt":
            return
        raise
    try:
        try:
            os.fsync(descriptor)
        except OSError as exc:
            unsupported = {errno.EINVAL, getattr(errno, "ENOTSUP", errno.EINVAL)}
            if os.name == "nt" or exc.errno in unsupported:
                return
            raise
    finally:
        os.close(descriptor)


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _copy_file_fsync(source: Path, destination: Path) -> str:
    """Copy and durably stage one file, returning the copied bytes' SHA256."""
    digest = hashlib.sha256()
    with source.open("rb") as source_handle, destination.open("wb") as destination_handle:
        while chunk := source_handle.read(1024 * 1024):
            digest.update(chunk)
            destination_handle.write(chunk)
        destination_handle.flush()
        os.fsync(destination_handle.fileno())
    _fsync_directory(destination.parent)
    return digest.hexdigest()


def _write_journal(transaction: Path, journal: dict[str, Any]) -> None:
    temporary = transaction / "journal.tmp"
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(journal, handle, indent=2, sort_keys=True)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, transaction / _JOURNAL_NAME)
    _fsync_directory(transaction)


def _read_journal(transaction: Path, generation: str | None = None) -> dict[str, Any]:
    path = transaction / _JOURNAL_NAME
    try:
        with path.open("rb") as handle:
            content = handle.read(_JOURNAL_LIMIT + 1)
        if len(content) > _JOURNAL_LIMIT:
            raise ReportError(f"Report recovery journal {path} is too large")
        journal = json.loads(content.decode("utf-8"))
        _validate_journal(transaction, journal, generation or transaction.name)
        return journal
    except ReportError:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError, TypeError, ValueError) as exc:
        raise ReportError(f"Cannot read valid report recovery journal {path}: {exc}") from exc


def _validate_journal(transaction: Path, journal: Any, generation: str) -> None:
    def invalid(detail: str) -> None:
        raise ReportError(
            f"Invalid report recovery journal {transaction / _JOURNAL_NAME}: {detail}"
        )

    if not isinstance(journal, dict):
        invalid("expected an object")
    if journal.get("schema_version") != 1:
        invalid("unsupported schema_version")
    if journal.get("generation") != generation or _GENERATION.fullmatch(generation) is None:
        invalid("generation does not match its transaction directory")
    if journal.get("state") not in {"PREPARED", "COMMITTED", "ROLLED_BACK"}:
        invalid("unknown state")
    for key in ("new", "old"):
        pair = journal.get(key)
        if not isinstance(pair, dict) or set(pair) != set(_NAMES):
            invalid(f"{key} must contain exactly the report pair")
        for name, expected in pair.items():
            if expected is None and key == "old":
                continue
            if not isinstance(expected, str) or _DIGEST.fullmatch(expected) is None:
                invalid(
                    f"{key}.{name} must be a SHA256 digest" + (" or null" if key == "old" else "")
                )
    swapped = journal.get("swapped")
    if (
        not isinstance(swapped, list)
        or any(name not in _NAMES for name in swapped)
        or len(set(swapped)) != len(swapped)
    ):
        invalid("swapped must list each root report name at most once")


def _root_path(root: Path, name: str) -> Path:
    return root / name


def _pair_matches(root: Path, expected: dict[str, str | None]) -> bool:
    for name in _NAMES:
        path = _root_path(root, name)
        wanted = expected[name]
        if wanted is None:
            if os.path.lexists(path):
                return False
        elif not os.path.lexists(path) or _hash_file(path) != wanted:
            return False
    return True


def _verify_copies(transaction: Path, directory: str, expected: dict[str, str | None]) -> None:
    for name in _NAMES:
        wanted = expected[name]
        path = transaction / directory / name
        if wanted is None:
            if os.path.lexists(path):
                raise ReportError(f"Unexpected recovery backup {path}")
            continue
        if not os.path.lexists(path) or _hash_file(path) != wanted:
            raise ReportError(f"Recovery file {path} does not match its recorded SHA256")


def _journal_entries(journal_root: Path) -> list[Path]:
    if not journal_root.exists():
        return []
    if journal_root.is_symlink() or not journal_root.is_dir():
        raise ReportError(f"Report recovery journal root {journal_root} must be a real directory")
    try:
        entries = sorted(journal_root.iterdir())
        for entry in entries:
            if not (_GENERATION.fullmatch(entry.name) or _TERMINAL.fullmatch(entry.name)):
                raise ReportError(
                    f"Unrecognized report recovery evidence {entry}; refusing deletion"
                )
        return entries
    except OSError as exc:
        raise ReportError(f"Cannot list report recovery journal {journal_root}: {exc}") from exc


def _finish(transaction: Path, journal: dict[str, Any], state: str) -> None:
    journal["state"] = state
    _write_journal(transaction, journal)
    terminal = transaction.with_name(f"{state.lower().replace('_', '')}-{transaction.name}")
    os.replace(transaction, terminal)
    _fsync_directory(terminal.parent)


def _restore_old(root: Path, transaction: Path, journal: dict[str, Any]) -> None:
    old = journal["old"]
    _verify_copies(transaction, "previous", old)
    if _pair_matches(root, old):
        return
    # Restore HTML first because publication replaces JSON first: an unlucky
    # second restore failure then leaves new HTML beside old JSON, never a
    # falsely complete new pair. Both journaled generations remain available.
    for name in reversed(_NAMES):
        destination = _root_path(root, name)
        backup = transaction / "previous" / name
        if old[name] is None:
            with suppress(FileNotFoundError):
                destination.unlink()
        else:
            restore = transaction / f"restore-{name}"
            _copy_file_fsync(backup, restore)
            os.replace(restore, destination)
        _fsync_directory(root)
    if not _pair_matches(root, old):
        raise ReportError("Restored report pair does not match its recorded SHA256")


def _recover_transaction(root: Path, transaction: Path) -> None:
    journal = _read_journal(transaction)
    state = journal["state"]
    try:
        if state == "COMMITTED":
            if not _pair_matches(root, journal["new"]):
                raise ReportError("Committed root report pair does not match its recorded SHA256")
            _finish(transaction, journal, "COMMITTED")
            return
        if state == "ROLLED_BACK":
            if not _pair_matches(root, journal["old"]):
                raise ReportError("Rolled-back root report pair does not match its recorded SHA256")
            _finish(transaction, journal, "ROLLED_BACK")
            return
        # A complete, verified new pair is safe to accept even if the process died
        # immediately after its second rename. Otherwise restore the old pair.
        if _pair_matches(root, journal["new"]):
            _finish(transaction, journal, "COMMITTED")
            return
        _restore_old(root, transaction, journal)
        _finish(transaction, journal, "ROLLED_BACK")
    except ReportError:
        raise
    except OSError as exc:
        raise ReportError(
            f"Cannot recover report publication {transaction}: {exc}; "
            f"recovery evidence preserved at {transaction}"
        ) from exc


def recover_reports(output_dir: str | Path) -> None:
    """Resolve all interrupted report pairs; retrying a resolved pair is a no-op.

    Failures are explicit and never delete the active transaction, staged new
    files, or previous-pair backups. Call from report publication or startup;
    the output lease is acquired reentrantly.
    """
    root = Path(output_dir).expanduser().resolve()
    with output_lease(root):
        journal_root = root / ".report-journal"
        for entry in _journal_entries(journal_root):
            if _TERMINAL.fullmatch(entry.name):
                prefix, generation = entry.name.split("-", 1)
                journal = _read_journal(entry, generation)
                expected_state = "ROLLED_BACK" if prefix == "rolledback" else "COMMITTED"
                if journal["state"] != expected_state:
                    raise ReportError(f"Terminal recovery journal state mismatch at {entry}")
                # Terminal generations are historical evidence. Later legitimate
                # publications may legitimately supersede their root hashes.
                continue
            if _GENERATION.fullmatch(entry.name) is None or entry.is_symlink():
                raise ReportError(
                    f"Unrecognized report recovery evidence {entry}; refusing deletion"
                )
            try:
                _recover_transaction(root, entry)
            except ReportError as exc:
                raise ReportError(f"{exc}; recovery evidence retained at {entry}") from exc


def _prepare(root: Path, staged_html: Path, staged_json: Path, transaction: Path) -> dict[str, Any]:
    new_sources = {"report.json": staged_json, "report.html": staged_html}
    transaction.mkdir()
    (transaction / "new").mkdir()
    (transaction / "previous").mkdir()
    new_hashes: dict[str, str] = {}
    old_hashes: dict[str, str | None] = {}
    for name in _NAMES:
        new_hashes[name] = _copy_file_fsync(new_sources[name], transaction / "new" / name)
        destination = _root_path(root, name)
        if os.path.lexists(destination):
            old_hashes[name] = _copy_file_fsync(destination, transaction / "previous" / name)
        else:
            old_hashes[name] = None
    journal = {
        "schema_version": 1,
        "generation": transaction.name,
        "state": "PREPARED",
        "new": new_hashes,
        "old": old_hashes,
        "swapped": [],
    }
    _write_journal(transaction, journal)
    _fsync_directory(transaction.parent)
    _fsync_directory(root)
    return journal


def _publish_prepared(
    root: Path, transaction: Path, journal: dict[str, Any], crash: str | None
) -> None:
    _crash_after(crash, "before_json")
    for name in _NAMES:
        swap = transaction / f"swap-{name}"
        _copy_file_fsync(transaction / "new" / name, swap)
        os.replace(swap, _root_path(root, name))
        journal["swapped"].append(name)
        _write_journal(transaction, journal)
        _fsync_directory(root)
        _crash_after(crash, "between" if name == "report.json" else "after_html")
    if not _pair_matches(root, journal["new"]):
        raise ReportError("Published report pair does not match its recorded SHA256")
    _finish(transaction, journal, "COMMITTED")
    _crash_after(crash, "committed")


def publish(
    staged_html: str | Path,
    staged_json: str | Path,
    output_dir: str | Path,
    *,
    _crash_after: str | None = None,
) -> tuple[Path, Path]:
    """Durably publish staged HTML/JSON at stable ``report.html``/``report.json``.

    The caller retains ownership of the two input files. Returns ``(html, json)``
    in the same order as ``report._render_reports``. ``_crash_after`` is private
    and exists solely for real ``os._exit`` subprocess boundary tests.
    """
    root = Path(output_dir).expanduser().resolve()
    staged = {"report.html": Path(staged_html), "report.json": Path(staged_json)}
    with output_lease(root):
        recover_reports(root)
        for name, source in staged.items():
            if same_file(source, _root_path(root, name)):
                raise ReportError(f"Report path {_root_path(root, name)} aliases its staged input")
        journal_root = root / ".report-journal"
        try:
            journal_root.mkdir(exist_ok=True)
            if journal_root.is_symlink() or not journal_root.is_dir():
                raise ReportError(f"Report journal root {journal_root} must be a real directory")
            transaction = journal_root / uuid4().hex
            journal = _prepare(root, staged["report.html"], staged["report.json"], transaction)
        except ReportError:
            raise
        except OSError as exc:
            # No root swap can have occurred before _prepare returns. It is safe
            # to remove only this known, unswapped transaction; failures to clean
            # it are reported rather than silently discarded.
            detail = ""
            if "transaction" in locals() and transaction.exists():
                try:
                    shutil.rmtree(transaction)
                    _fsync_directory(journal_root)
                except OSError as cleanup_exc:
                    detail = (
                        f"; incomplete staging evidence remains at {transaction}: {cleanup_exc}"
                    )
            raise ReportError(f"Cannot stage report pair: {exc}{detail}") from exc
        try:
            _publish_prepared(root, transaction, journal, _crash_after)
        except (OSError, ReportError) as exc:
            try:
                recover_reports(root)
            except ReportError as recovery_exc:
                raise ReportError(
                    f"Cannot publish report pair: {exc}; rollback also failed for {recovery_exc}"
                ) from exc
            raise ReportError(f"Cannot publish report pair: {exc}") from exc
    return root / "report.html", root / "report.json"
