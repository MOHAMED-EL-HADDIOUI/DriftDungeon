"""Safety tests for explicit experiment evidence deletion."""

from pathlib import Path

import pytest

from driftdungeon.artifact_lifecycle import clean_runs
from driftdungeon.errors import DataError


def make_directory_link(link: Path, target: Path) -> None:
    """Exercise link handling where the OS permits creating test links."""
    try:
        link.symlink_to(target, target_is_directory=True)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"directory symlink creation unavailable: {exc}")


def make_run(root: Path, run_id: str) -> Path:
    run = root / "runs" / run_id
    run.mkdir(parents=True)
    (run / "clean-snapshot.jsonl").write_text('{"id": 1}\n', encoding="utf-8")
    (run / "manifest.json").write_text('{"schema": 1}\n', encoding="utf-8")
    return run


def test_cleanup_preview_preserves_reports_and_run(tmp_path: Path) -> None:
    run = make_run(tmp_path, "a" * 32)
    (tmp_path / "report.html").write_text("report", encoding="utf-8")
    selected = clean_runs(tmp_path, run_id="a" * 32, confirm=False)
    assert selected == ["a" * 32]
    assert run.is_dir()
    assert (tmp_path / "report.html").read_text(encoding="utf-8") == "report"


def test_cleanup_removes_only_selected_run_with_confirmation(tmp_path: Path) -> None:
    selected = make_run(tmp_path, "a" * 32)
    retained = make_run(tmp_path, "b" * 32)
    source = tmp_path / "source.jsonl"
    source.write_text("keep", encoding="utf-8")
    (tmp_path / "report.json").write_text("keep", encoding="utf-8")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep", encoding="utf-8")
    make_directory_link(selected / "escape", outside)
    assert clean_runs(tmp_path, run_id="a" * 32, confirm=True) == ["a" * 32]
    assert not selected.exists()
    assert retained.is_dir()
    assert (outside / "keep.txt").read_text(encoding="utf-8") == "keep"
    assert source.read_text(encoding="utf-8") == "keep"
    assert (tmp_path / "report.json").read_text(encoding="utf-8") == "keep"


def test_cleanup_rejects_ambiguous_or_unsafe_selection(tmp_path: Path) -> None:
    with pytest.raises(DataError, match="run ID or --all-runs"):
        clean_runs(tmp_path, confirm=True)
    with pytest.raises(DataError, match="exactly one"):
        clean_runs(tmp_path, run_id="a" * 32, all_runs=True, confirm=True)
    with pytest.raises(DataError, match="32 lowercase hexadecimal"):
        clean_runs(tmp_path, run_id="../outside", confirm=True)
    with pytest.raises(DataError, match="No matching"):
        clean_runs(tmp_path, run_id="c" * 32, confirm=True)


def test_cleanup_all_preserves_recovery_evidence(tmp_path: Path) -> None:
    run = make_run(tmp_path, "a" * 32)
    recovery = tmp_path / ".report-recovery-deadbeef"
    recovery.mkdir()
    (recovery / "report.html").write_text("recover me", encoding="utf-8")
    assert clean_runs(tmp_path, all_runs=True, confirm=True) == [run.name]
    assert not run.exists()
    assert (recovery / "report.html").read_text(encoding="utf-8") == "recover me"


def test_cleanup_all_rejects_linked_run_directory(tmp_path: Path) -> None:
    root = tmp_path / "reports"
    (root / "runs").mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep", encoding="utf-8")
    make_directory_link(root / "runs" / ("d" * 32), outside)
    with pytest.raises(DataError, match="not a regular run directory"):
        clean_runs(root, all_runs=True, confirm=True)
    assert (outside / "keep.txt").read_text(encoding="utf-8") == "keep"


def test_cleanup_rejects_linked_runs_root(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (tmp_path / "reports").mkdir()
    make_directory_link(tmp_path / "reports" / "runs", outside)
    with pytest.raises(DataError, match="runs directory must not be a link"):
        clean_runs(tmp_path / "reports", all_runs=True, confirm=True)
