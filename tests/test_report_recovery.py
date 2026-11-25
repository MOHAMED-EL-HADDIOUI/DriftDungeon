"""Crash safety, rollback compatibility, and recovery evidence tests."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from driftdungeon.artifact_lifecycle import clean_runs
from driftdungeon.errors import ReportError
from driftdungeon.report_publication import publish, recover_reports

OLD_HTML = "previous html\n"
OLD_JSON = '{"generation": "old", "complete": true}\n'
NEW_HTML = "new html\n"
NEW_JSON = '{"generation": "new"}\n'


def _pair(root: Path) -> tuple[str | None, str | None]:
    return tuple(
        (root / name).read_text(encoding="utf-8") if (root / name).exists() else None
        for name in ("report.html", "report.json")
    )


def _write_pair(root: Path, html: str, json_text: str) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / "report.html").write_text(html, encoding="utf-8")
    (root / "report.json").write_text(json_text, encoding="utf-8")


def _staged_pair(parent: Path, html: str = NEW_HTML, json_text: str = NEW_JSON):
    staged = parent / "staged"
    _write_pair(staged, html, json_text)
    return staged / "report.html", staged / "report.json"


def _crash(root: Path, boundary: str) -> None:
    environment = os.environ.copy()
    source = str(Path(__file__).parents[1] / "src")
    environment["PYTHONPATH"] = os.pathsep.join([source, environment.get("PYTHONPATH", "")])
    result = subprocess.run(
        [
            sys.executable,
            str(Path(__file__).with_name("publication_crash_helper.py")),
            boundary,
            str(root),
        ],
        env=environment,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode != 0, (result.stdout, result.stderr)


@pytest.mark.parametrize(
    ("boundary", "before"),
    [("before_json", True), ("between", True), ("after_html", False), ("committed", False)],
)
def test_real_process_crash_recovers_or_commits_whole_pair(
    tmp_path: Path, boundary: str, before: bool
) -> None:
    root = tmp_path / "reports"
    _write_pair(root, OLD_HTML, OLD_JSON)
    _crash(root, boundary)
    if before:
        assert _pair(root) != (NEW_HTML, NEW_JSON)
    recover_reports(root)
    assert _pair(root) == (OLD_HTML, OLD_JSON) if before else (NEW_HTML, NEW_JSON)
    for _ in range(2):
        recover_reports(root)
    assert _pair(root) == (OLD_HTML, OLD_JSON) if before else (NEW_HTML, NEW_JSON)
    expected_state = "rolledback" if before else "committed"
    assert list(root.glob(f".report-journal/{expected_state}-*"))


@pytest.mark.parametrize("boundary", ["before_json", "between", "after_html"])
def test_real_process_crash_with_no_previous_generation_has_no_partial_pair(
    tmp_path: Path, boundary: str
) -> None:
    root = tmp_path / "reports"
    root.mkdir()
    _crash(root, boundary)
    recover_reports(root)
    expected = (None, None) if boundary != "after_html" else (NEW_HTML, NEW_JSON)
    assert _pair(root) == expected


def test_recovery_is_idempotent_and_cleanup_preserves_journal_and_unrelated_runs(
    tmp_path: Path,
) -> None:
    root = tmp_path / "reports"
    run = root / "runs" / ("a" * 32)
    run.mkdir(parents=True)
    _write_pair(root, OLD_HTML, OLD_JSON)
    html_path, json_path = _staged_pair(tmp_path)
    publish(html_path, json_path, root)
    _crash(root, "between")
    clean_runs(root, all_runs=True, confirm=True)
    assert (root / ".report-journal").is_dir()
    assert not run.exists()
    recover_reports(root)
    recover_reports(root)
    assert _pair(root) == (NEW_HTML, NEW_JSON)


def test_next_publication_recovers_interrupted_pair_before_publishing(tmp_path: Path) -> None:
    root = tmp_path / "reports"
    _write_pair(root, OLD_HTML, OLD_JSON)
    _crash(root, "between")
    html_path, json_path = _staged_pair(tmp_path, "third html\n", '{"generation": "third"}\n')
    publish(html_path, json_path, root)
    assert _pair(root) == ("third html\n", '{"generation": "third"}\n')
    assert not list((root / ".report-journal").glob("[0-9a-f]" * 32))


def test_retained_terminal_journals_do_not_block_later_publications(tmp_path: Path) -> None:
    root = tmp_path / "reports"
    _write_pair(root, OLD_HTML, OLD_JSON)
    html_path, json_path = _staged_pair(tmp_path, "second html\n", '{"generation": "second"}\n')
    publish(html_path, json_path, root)
    _crash(root, "between")
    recover_reports(root)
    assert list(root.glob(".report-journal/rolledback-*"))
    third_html, third_json = _staged_pair(
        tmp_path / "third", "third html\n", '{"generation": "third"}\n'
    )
    publish(third_html, third_json, root)
    fourth_html, fourth_json = _staged_pair(
        tmp_path / "fourth", "fourth html\n", '{"generation": "fourth"}\n'
    )
    publish(fourth_html, fourth_json, root)
    recover_reports(root)
    assert _pair(root) == ("fourth html\n", '{"generation": "fourth"}\n')
    assert list(root.glob(".report-journal/rolledback-*"))
    assert len(list(root.glob(".report-journal/committed-*"))) == 3


def test_ordinary_replace_error_restores_previous_pair(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "reports"
    _write_pair(root, OLD_HTML, OLD_JSON)
    html_path, json_path = _staged_pair(tmp_path)
    original_replace = os.replace
    failures = 0

    def fail_html(source, destination) -> None:
        nonlocal failures
        if Path(destination) == root / "report.html" and not failures:
            failures += 1
            raise OSError("injected publication failure")
        original_replace(source, destination)

    monkeypatch.setattr("driftdungeon.report_publication.os.replace", fail_html)
    with pytest.raises(ReportError, match="injected publication failure"):
        publish(html_path, json_path, root)
    assert _pair(root) == (OLD_HTML, OLD_JSON)
    assert not list((root / ".report-journal").glob("[0-9a-f]" * 32))


def test_first_publication_error_removes_new_partial_pair(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "reports"
    root.mkdir()
    html_path, json_path = _staged_pair(tmp_path)
    original_replace = os.replace
    failures = 0

    def fail_html(source, destination) -> None:
        nonlocal failures
        if Path(destination) == root / "report.html" and not failures:
            failures += 1
            raise OSError("injected publication failure")
        original_replace(source, destination)

    monkeypatch.setattr("driftdungeon.report_publication.os.replace", fail_html)
    with pytest.raises(ReportError, match="injected publication failure"):
        publish(html_path, json_path, root)
    assert _pair(root) == (None, None)


def test_rollback_failure_preserves_old_new_and_journal_evidence(
    tmp_path: Path, monkeypatch
) -> None:
    root = tmp_path / "reports"
    _write_pair(root, OLD_HTML, OLD_JSON)
    html_path, json_path = _staged_pair(tmp_path)
    original_replace = os.replace
    failures = 0

    def fail_html(source, destination) -> None:
        nonlocal failures
        is_rollback = Path(source).name in {"restore-report.html", "restore-report.json"}
        if Path(destination) == root / "report.html" and (is_rollback or not failures):
            failures += 1
            raise OSError("persistent publication failure")
        original_replace(source, destination)

    monkeypatch.setattr("driftdungeon.report_publication.os.replace", fail_html)
    with pytest.raises(ReportError, match="rollback also failed") as error:
        publish(html_path, json_path, root)
    assert ".report-journal" in str(error.value)
    transaction = next((root / ".report-journal").iterdir())
    assert (transaction / "previous" / "report.html").read_text(encoding="utf-8") == OLD_HTML
    assert (transaction / "new" / "report.html").read_text(encoding="utf-8") == NEW_HTML
    # The failed restore leaves a known mixed pair, but never destroys either copy.
    assert _pair(root) == (OLD_HTML, NEW_JSON)
    with pytest.raises(ReportError):
        recover_reports(root)
    assert (transaction / "previous" / "report.html").read_text(encoding="utf-8") == OLD_HTML

    monkeypatch.setattr("driftdungeon.report_publication.os.replace", original_replace)
    recover_reports(root)
    assert _pair(root) == (OLD_HTML, OLD_JSON)
    assert not list((root / ".report-journal").glob("[0-9a-f]" * 32))


def test_corrupt_backup_fails_recovery_without_deleting_any_evidence(tmp_path: Path) -> None:
    root = tmp_path / "reports"
    _write_pair(root, OLD_HTML, OLD_JSON)
    _crash(root, "between")
    transaction = next((root / ".report-journal").iterdir())
    backup = transaction / "previous" / "report.json"
    backup.write_text("damaged old json", encoding="utf-8")
    before = _pair(root)
    with pytest.raises(ReportError, match="SHA256"):
        recover_reports(root)
    assert _pair(root) == before
    assert backup.read_text(encoding="utf-8") == "damaged old json"
    assert (transaction / "new" / "report.json").read_text(encoding="utf-8") == NEW_JSON


def test_corrupt_journal_is_reported_and_not_removed(tmp_path: Path) -> None:
    root = tmp_path / "reports"
    transaction = root / ".report-journal" / ("d" * 32)
    transaction.mkdir(parents=True)
    journal = transaction / "journal.json"
    journal.write_text("not json", encoding="utf-8")
    with pytest.raises(ReportError, match="journal"):
        recover_reports(root)
    assert journal.read_text(encoding="utf-8") == "not json"


def test_unrecognized_evidence_is_never_deleted(tmp_path: Path) -> None:
    root = tmp_path / "reports"
    unrelated = root / ".report-journal" / "operator-files"
    unrelated.mkdir(parents=True)
    evidence = unrelated / "keep.txt"
    evidence.write_text("keep", encoding="utf-8")
    with pytest.raises(ReportError, match="refusing deletion"):
        recover_reports(root)
    assert evidence.read_text(encoding="utf-8") == "keep"
