"""Audit storage helpers: bounded text reads and atomic single-file replacement."""

import json
import os
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any

from driftdungeon.errors import DataError

_HELD_LEASES: set[Path] = set()


def same_file(first: str | Path, second: str | Path) -> bool:
    """Detect path and hard-link aliases without following nonexistent outputs."""
    first_path = Path(first)
    second_path = Path(second)
    if first_path.resolve() == second_path.resolve():
        return True
    try:
        return os.path.samefile(first_path, second_path)
    except OSError:
        return False


def read_text_bounded(path: str | Path, max_bytes: int, *, label: str) -> str:
    """Reject oversized text before decoding or allocating its parsed representation."""
    input_path = Path(path)
    try:
        with input_path.open("rb") as handle:
            content = handle.read(max_bytes + 1)
    except OSError as exc:
        raise DataError(f"Cannot read {label} {input_path}: {exc}") from exc
    if len(content) > max_bytes:
        raise DataError(f"{label.capitalize()} {input_path} exceeds the {max_bytes:,}-byte limit")
    try:
        return content.decode("utf-8")
    except UnicodeError as exc:
        raise DataError(f"{label.capitalize()} {input_path} is not valid UTF-8: {exc}") from exc


def read_json_bounded(path: str | Path, max_bytes: int, *, label: str) -> Any:
    """Decode one bounded UTF-8 JSON document with consistent domain errors."""
    try:
        return json.loads(read_text_bounded(path, max_bytes, label=label))
    except json.JSONDecodeError as exc:
        raise DataError(f"{label.capitalize()} {path} is not valid UTF-8 JSON: {exc}") from exc


def atomic_write_text(path: str | Path, write: Callable[[Any], None], *, label: str) -> None:
    """Replace one file atomically; never truncate an existing destination on failure."""
    destination = Path(path)
    temporary: Path | None = None
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        descriptor, name = tempfile.mkstemp(prefix=f".{destination.name}.", dir=destination.parent)
        temporary = Path(name)
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            write(handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, destination)
        temporary = None
    except OSError as exc:
        raise DataError(f"Cannot write {label} {destination}: {exc}") from exc
    finally:
        if temporary is not None:
            with suppress(FileNotFoundError):
                temporary.unlink()


@contextmanager
def output_lease(output_dir: str | Path) -> Iterator[None]:
    """Serialize cooperating local experiment and report publishers for one output root."""
    root = Path(output_dir).expanduser().resolve()
    if root in _HELD_LEASES:
        yield
        return
    try:
        root.mkdir(parents=True, exist_ok=True)
        handle = (root / ".driftdungeon.lock").open("a+b")
    except OSError as exc:
        raise DataError(f"Cannot open output publication lease {root}: {exc}") from exc
    try:
        try:
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise DataError(
                f"Output directory {root} is used by another experiment or report publication"
            ) from exc
        _HELD_LEASES.add(root)
        yield
    finally:
        try:
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        handle.close()
        _HELD_LEASES.discard(root)
