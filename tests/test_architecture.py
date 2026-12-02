"""Executable dependency-boundary and static report trust checks."""

import ast
from pathlib import Path

import pytest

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


# ARCH-004: Data-access modules (artifact_io, io, config, artifact_lifecycle) must not
# import presentation-layer symbols (typer, jinja2, cli, report, report_presenter,
# report_publication) or business-service symbols (scenario_runner, corrupt, assertions,
# runner).  Cited by Requirements 2.5 and 3.1.
def test_data_access_does_not_depend_on_presentation_or_business_services() -> None:
    data_access_files = (
        "artifact_io.py",
        "io.py",
        "config.py",
        "artifact_lifecycle.py",
    )
    forbidden_presentation = {
        "typer",
        "jinja2",
        "driftdungeon.cli",
        "driftdungeon.report",
        "driftdungeon.report_presenter",
        "driftdungeon.report_publication",
    }
    forbidden_business = {
        "driftdungeon.scenario_runner",
        "driftdungeon.corrupt",
        "driftdungeon.assertions",
        "driftdungeon.runner",
    }
    forbidden = forbidden_presentation | forbidden_business
    for name in data_access_files:
        dependencies = imports(SOURCE / name)
        for dep in forbidden:
            assert dep not in dependencies, f"{name} must not import {dep!r}"


def test_source_has_no_unsafe_deserialization_or_shell_default() -> None:
    for path in SOURCE.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
                assert not (node.value.id == "yaml" and node.attr == "load"), path
            if isinstance(node, ast.Name):
                assert node.id not in {"eval", "exec"}, path


def test_kafka_adapter_bounded_imports() -> None:
    # ARCH-003: kafka_adapter must only reference allowed driftdungeon sub-modules.
    # Requirements 2.7, 3.4
    allowed = {
        "driftdungeon.io",
        "driftdungeon.models",
        "driftdungeon.errors",
        "driftdungeon.artifact_io",
    }
    deps = imports(SOURCE / "kafka_adapter.py")
    driftdungeon_deps = {d for d in deps if d.startswith("driftdungeon.")}
    assert driftdungeon_deps <= allowed, (
        f"kafka_adapter.py imports disallowed driftdungeon modules: {driftdungeon_deps - allowed}"
    )


# ARCH-007: Every fault injector module must call register_injector exactly once,
# ensuring the registry stays consistent with the module set.
# Cited by Requirements 3.5.
def test_all_public_fault_injectors_are_registered() -> None:
    injector_files = [
        "duplicates.py",
        "late_arrival.py",
        "timezone.py",
        "schema.py",
        "null_injection.py",
    ]
    faults_dir = SOURCE / "faults"
    for filename in injector_files:
        path = faults_dir / filename
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        register_calls = [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and (
                (isinstance(node.func, ast.Name) and node.func.id == "register_injector")
                or (isinstance(node.func, ast.Attribute) and node.func.attr == "register_injector")
            )
        ]
        assert len(register_calls) == 1, (
            f"{filename} must call register_injector exactly once, found {len(register_calls)}"
        )


# ARCH-003: Process Integration modules (runner, output_integrity, process_control) must not
# import presentation-layer symbols. Enforces Requirements 2.6 and 3.2.
def test_process_integration_does_not_depend_on_presentation() -> None:
    forbidden = (
        "typer",
        "jinja2",
        "driftdungeon.cli",
        "driftdungeon.report",
        "driftdungeon.report_presenter",
        "driftdungeon.report_publication",
    )
    for name in ("runner.py", "output_integrity.py", "process_control.py"):
        dependencies = imports(SOURCE / name)
        for symbol in forbidden:
            assert symbol not in dependencies, f"{name} must not import {symbol!r}"


def test_domain_models_have_no_internal_layer_dependencies() -> None:
    # ARCH-003: Domain models and errors must not import any other driftdungeon.*
    # module. This keeps the core layer dependency-free and invertible.
    # Validates: Requirements 2.4, 3.3
    for name in ("models.py", "errors.py"):
        for dep in imports(SOURCE / name):
            assert not dep.startswith("driftdungeon."), (
                f"{name} must not import internal module {dep!r}"
            )


# ARCH-017: PipelineSpec.shell must default to False to prevent accidental shell
# injection when users omit the field.  Cited by Requirements 3.6 and 7.4.
def test_pipeline_spec_shell_default_is_false() -> None:
    tree = ast.parse((SOURCE / "models.py").read_text(encoding="utf-8"))

    # Locate the PipelineSpec class definition.
    pipeline_class: ast.ClassDef | None = None
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "PipelineSpec":
            pipeline_class = node
            break
    assert pipeline_class is not None, "PipelineSpec class not found in models.py"

    # Scan the class body for the `shell` field assignment.
    shell_default: bool | None = None
    for stmt in pipeline_class.body:
        # Match `shell: bool = <value>` (AnnAssign) or `shell = <value>` (Assign).
        if isinstance(stmt, ast.AnnAssign):
            target = stmt.target
            if isinstance(target, ast.Name) and target.id == "shell":
                value = stmt.value
                if isinstance(value, ast.Constant):
                    shell_default = value.value
                elif isinstance(value, ast.Call):
                    # Field(False, ...) or Field(default=False, ...)
                    if value.args and isinstance(value.args[0], ast.Constant):
                        shell_default = value.args[0].value
                    else:
                        for kw in value.keywords:
                            if kw.arg == "default" and isinstance(kw.value, ast.Constant):
                                shell_default = kw.value.value
                break
        elif isinstance(stmt, ast.Assign):
            for target in stmt.targets:
                if isinstance(target, ast.Name) and target.id == "shell":
                    value = stmt.value
                    if isinstance(value, ast.Constant):
                        shell_default = value.value
                    break

    assert shell_default is not None, "shell field not found in PipelineSpec"
    assert shell_default is False, (
        f"PipelineSpec.shell must default to False to prevent shell injection, "
        f"got {shell_default!r}"
    )


# Property 5: PipelineSpec shell default is False for all current and future definitions. Validates: Requirements 3.6, 7.4
def test_property_pipeline_spec_shell_default_safety() -> None:
    tree = ast.parse((SOURCE / "models.py").read_text(encoding="utf-8"))

    pipeline_classes: list[ast.ClassDef] = [
        node for node in ast.walk(tree) if isinstance(node, ast.ClassDef) and node.name == "PipelineSpec"
    ]

    assert len(pipeline_classes) >= 1, "PipelineSpec class not found in models.py — was it renamed?"

    for pipeline_class in pipeline_classes:
        shell_default: bool | None = None
        for stmt in pipeline_class.body:
            if isinstance(stmt, ast.AnnAssign):
                target = stmt.target
                if isinstance(target, ast.Name) and target.id == "shell":
                    value = stmt.value
                    if isinstance(value, ast.Constant):
                        shell_default = value.value
                    elif isinstance(value, ast.Call):
                        if value.args and isinstance(value.args[0], ast.Constant):
                            shell_default = value.args[0].value
                        else:
                            for kw in value.keywords:
                                if kw.arg == "default" and isinstance(kw.value, ast.Constant):
                                    shell_default = kw.value.value
                    break
            elif isinstance(stmt, ast.Assign):
                for target in stmt.targets:
                    if isinstance(target, ast.Name) and target.id == "shell":
                        value = stmt.value
                        if isinstance(value, ast.Constant):
                            shell_default = value.value
                        break

        assert shell_default is not None, "shell field not found in PipelineSpec"
        assert shell_default is not True, (
            "PipelineSpec.shell must never default to True — shell injection risk"
        )
        assert shell_default is False, (
            f"PipelineSpec.shell must default to False, got {shell_default!r}"
        )


# Property 2: Dependency direction rules hold for every module in Data Access layer. Validates: Requirements 2.5, 3.1
@pytest.mark.parametrize("module_name", ["artifact_io.py", "io.py", "config.py", "artifact_lifecycle.py"])
def test_property_data_access_layer_isolation(module_name: str) -> None:
    forbidden_presentation = {
        "typer",
        "jinja2",
        "driftdungeon.cli",
        "driftdungeon.report",
        "driftdungeon.report_presenter",
        "driftdungeon.report_publication",
    }
    forbidden_business = {
        "driftdungeon.scenario_runner",
        "driftdungeon.corrupt",
        "driftdungeon.assertions",
        "driftdungeon.runner",
    }
    forbidden = forbidden_presentation | forbidden_business
    deps = imports(SOURCE / module_name)
    for dep in forbidden:
        assert dep not in deps, f"{module_name} must not import {dep!r}"


# Property 4: Fault injector registry is complete and non-duplicate. Validates: Requirements 3.5
@pytest.mark.parametrize(
    "injector_file",
    [
        "duplicates.py",
        "late_arrival.py",
        "timezone.py",
        "schema.py",
        "null_injection.py",
    ],
)
def test_property_fault_injector_completeness(injector_file: str) -> None:
    path = SOURCE / "faults" / injector_file
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    register_calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and (
            (isinstance(node.func, ast.Name) and node.func.id == "register_injector")
            or (isinstance(node.func, ast.Attribute) and node.func.attr == "register_injector")
        )
    ]
    assert len(register_calls) == 1, (
        f"{injector_file} must call register_injector exactly once, found {len(register_calls)}"
    )


# Property 2: Dependency direction rules hold for every module in Domain Models layer. Validates: Requirements 2.4, 3.3
@pytest.mark.parametrize("module_name", ["models.py", "errors.py"])
def test_property_domain_model_isolation(module_name: str) -> None:
    deps = imports(SOURCE / module_name)
    internal = [d for d in deps if d.startswith("driftdungeon.")]
    assert internal == [], (
        f"{module_name} must not import any driftdungeon.* module, found: {internal}"
    )


# Property 2: Dependency direction rules hold for every module in Process Integration layer. Validates: Requirements 2.6, 3.2
@pytest.mark.parametrize("module_name", ["runner.py", "output_integrity.py", "process_control.py"])
def test_property_process_integration_layer_isolation(module_name: str) -> None:
    forbidden = {
        "typer",
        "jinja2",
        "driftdungeon.cli",
        "driftdungeon.report",
        "driftdungeon.report_presenter",
        "driftdungeon.report_publication",
    }
    dependencies = imports(SOURCE / module_name)
    violations = forbidden & dependencies
    assert not violations, (
        f"{module_name} must not import Presentation-layer symbols: {violations}"
    )


# Property 6: Offline test suite is non-regressive under any audit refactor. Validates: Requirements 3.7, 3.8, 5.2, 5.3, 8.1, 8.3
def test_property_offline_suite_non_regression() -> None:
    import subprocess
    import sys
    import re

    result = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-m", "not integration"],
        capture_output=True,
        text=True,
    )
    assert result.returncode in (0, 5), (
        f"pytest --collect-only failed with returncode {result.returncode}:\n{result.stderr}"
    )
    # pytest -q --collect-only ends with a summary like "163 tests collected in 1.23s"
    match = re.search(r"(\d+)\s+tests?\s+collected", result.stdout)
    assert match is not None, (
        f"Could not parse collection count from pytest output:\n{result.stdout}"
    )
    collected = int(match.group(1))
    assert collected >= 89, (
        f"Test suite regression detected: only {collected} tests collected, expected >= 89"
    )


# Property 7: Every confirmed P0/P1 violation has a named regression test. Validates: Requirements 5.1, 5.3
def test_property_all_arch_rules_have_regression_tests() -> None:
    source = Path(__file__).read_text(encoding="utf-8")
    tree = ast.parse(source, filename=__file__)
    defined_tests = {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef)
    }
    required = {
        "test_business_and_storage_layers_do_not_depend_on_interfaces",
        "test_presentation_does_not_bypass_domain_services",
        "test_report_javascript_has_no_network_or_html_injection_surface",
        "test_report_autoescape_is_enabled_and_only_static_assets_are_safe",
        "test_source_has_no_unsafe_deserialization_or_shell_default",
        "test_data_access_does_not_depend_on_presentation_or_business_services",
        "test_process_integration_does_not_depend_on_presentation",
        "test_domain_models_have_no_internal_layer_dependencies",
        "test_kafka_adapter_bounded_imports",
        "test_all_public_fault_injectors_are_registered",
        "test_pipeline_spec_shell_default_is_false",
    }
    for name in required:
        assert name in defined_tests, (
            f"Architecture guardrail test missing: {name!r} — "
            "add it to tests/test_architecture.py or the regression coverage is incomplete"
        )
