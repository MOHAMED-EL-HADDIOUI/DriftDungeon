from pathlib import Path

from typer.testing import CliRunner

from driftdungeon.cli import app


def test_cli_version() -> None:
    result = CliRunner().invoke(app, ["--version"])
    assert result.exit_code == 0
    assert "0.1.0" in result.stdout


def test_cli_demo_exit_codes_and_reports(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(Path(__file__).parents[1])
    result = CliRunner().invoke(app, ["demo", "--output-dir", str(tmp_path / "demo")])
    assert result.exit_code == 1
    assert "vulnerable" in result.stdout
    assert (tmp_path / "demo" / "report.html").is_file()
    assert (tmp_path / "demo" / "report.json").is_file()


def test_cli_validate_and_corrupt(tmp_path: Path) -> None:
    root = Path(__file__).parents[1] / "examples" / "timezone-demo"
    result = CliRunner().invoke(app, ["validate", str(root / "scenario.yaml")])
    assert result.exit_code == 0
    result = CliRunner().invoke(
        app,
        [
            "corrupt",
            str(root / "scenario.yaml"),
            "--output",
            str(tmp_path / "out.jsonl"),
            "--manifest",
            str(tmp_path / "manifest.json"),
        ],
    )
    assert result.exit_code == 0
    assert (tmp_path / "out.jsonl").is_file()
    assert (tmp_path / "manifest.json").is_file()


def test_cli_clean_requires_explicit_selection_and_confirmation(tmp_path: Path) -> None:
    run = tmp_path / "reports" / "runs" / ("a" * 32)
    run.mkdir(parents=True)
    (run / "manifest.json").write_text("{}", encoding="utf-8")
    (tmp_path / "reports" / "report.html").write_text("keep", encoding="utf-8")
    missing = CliRunner().invoke(app, ["clean", "--output-dir", str(tmp_path / "reports")])
    assert missing.exit_code == 2
    assert "Select a run ID" in missing.output
    preview = CliRunner().invoke(
        app,
        ["clean", "a" * 32, "--output-dir", str(tmp_path / "reports")],
    )
    assert preview.exit_code == 0
    assert "Preview" in preview.stdout
    assert run.is_dir()
    deleted = CliRunner().invoke(
        app,
        ["clean", "a" * 32, "--output-dir", str(tmp_path / "reports"), "--yes"],
    )
    assert deleted.exit_code == 0
    assert not run.exists()
    assert (tmp_path / "reports" / "report.html").read_text(encoding="utf-8") == "keep"


def test_cli_invalid_scenario_returns_two(tmp_path: Path) -> None:
    path = tmp_path / "bad.yaml"
    path.write_text("name: bad\n", encoding="utf-8")
    result = CliRunner().invoke(app, ["validate", str(path)])
    assert result.exit_code == 2
