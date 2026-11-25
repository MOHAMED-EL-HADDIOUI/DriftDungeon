"""Executable dependency-boundary and static report trust checks."""

import ast
from pathlib import Path

SOURCE = Path(__file__).parents[1] / "src" / "driftdungeon"


def imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    result: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            result.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            result.add(node.module)
    return result


def test_business_and_storage_layers_do_not_depend_on_interfaces() -> None:
    for path in SOURCE.rglob("*.py"):
        if path.name in {"cli.py", "__main__.py", "report.py", "report_presenter.py"}:
            continue
        dependencies = imports(path)
        assert "typer" not in dependencies, path
        assert "jinja2" not in dependencies, path
        assert "driftdungeon.report" not in dependencies, path
        assert "driftdungeon.cli" not in dependencies, path


def test_presentation_does_not_bypass_domain_services() -> None:
    for name in ("report.py", "report_presenter.py", "cli.py"):
        dependencies = imports(SOURCE / name)
        assert "driftdungeon.faults.duplicates" not in dependencies
        assert "driftdungeon.faults.timezone" not in dependencies
        assert "subprocess" not in dependencies
    cli_tree = ast.parse((SOURCE / "cli.py").read_text(encoding="utf-8"))
    assert not any(
        isinstance(node, ast.ImportFrom) and node.module == "driftdungeon.io"
        for node in ast.walk(cli_tree)
    )


def test_report_javascript_has_no_network_or_html_injection_surface() -> None:
    source = (SOURCE / "templates" / "report.js").read_text(encoding="utf-8")
    forbidden = (
        "fetch(",
        "XMLHttpRequest",
        "WebSocket(",
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "document.write",
        "eval(",
        "new Function(",
        "import(",
    )
    assert all(pattern not in source for pattern in forbidden)


def test_report_autoescape_is_enabled_and_only_static_assets_are_safe() -> None:
    source = (SOURCE / "report.py").read_text(encoding="utf-8")
    assert "select_autoescape" in source
    assert "Markup(css)" in source
    assert "Markup(javascript)" in source
    assert "Markup(report" not in source
    assert "Markup(manifest" not in source


def test_source_has_no_unsafe_deserialization_or_shell_default() -> None:
    for path in SOURCE.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
                assert not (node.value.id == "yaml" and node.attr == "load"), path
            if isinstance(node, ast.Name):
                assert node.id not in {"eval", "exec"}, path
