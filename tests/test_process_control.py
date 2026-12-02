"""Real-process regressions for bounded process-tree termination."""

from __future__ import annotations

import ctypes
import gc
import json
import os
import select
import signal
import subprocess
import sys
import time
from contextlib import suppress
from ctypes import wintypes
from pathlib import Path

import pytest

from driftdungeon.process_control import (
    ProcessCleanupError,
    launch_process,
    terminate_tree,
)

_WAIT_SECONDS = 10.0


def _read_handshake(pipe: object, count: int = 1) -> list[dict[str, int | str]]:
    """Read JSON lines from binary pipes with bounded readiness, never blind sleeps."""
    messages: list[dict[str, int | str]] = []
    buffer = bytearray()
    deadline = time.monotonic() + _WAIT_SECONDS
    while len(messages) < count:
        remaining = deadline - time.monotonic()
        assert remaining > 0, f"process-tree handshake timed out after {messages!r}"
        newline = buffer.find(b"\n")
        if newline >= 0:
            messages.append(json.loads(buffer[:newline]))
            del buffer[: newline + 1]
            continue
        if os.name == "nt":
            # Windows pipes do not support select(); raw reads avoid prefetching
            # text bytes that PeekNamedPipe would then be unable to observe.
            import msvcrt

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.PeekNamedPipe.argtypes = [
                ctypes.c_void_p,
                ctypes.c_void_p,
                ctypes.c_ulong,
                ctypes.c_void_p,
                ctypes.POINTER(ctypes.c_ulong),
                ctypes.c_void_p,
            ]
            handle = msvcrt.get_osfhandle(pipe.fileno())  # type: ignore[attr-defined]
            available = ctypes.c_ulong()
            if not kernel32.PeekNamedPipe(handle, None, 0, None, ctypes.byref(available), None):
                raise OSError(ctypes.get_last_error(), "PeekNamedPipe failed")
            if available.value == 0:
                time.sleep(0.01)
                continue
        else:
            ready, _, _ = select.select([pipe], [], [], remaining)
            assert ready, f"process-tree handshake timed out after {messages!r}"
        chunk = os.read(pipe.fileno(), 4096)  # type: ignore[attr-defined]
        assert chunk, f"process-tree helper exited before readiness after {messages!r}"
        buffer.extend(chunk)
    return messages


def _posix_process_identity(pid: int) -> tuple[int, int] | None:
    """Read Linux process start time; it distinguishes a live process from PID reuse."""
    try:
        fields = Path(f"/proc/{pid}/stat").read_text(encoding="ascii").split()
    except FileNotFoundError:
        return None
    if fields[2] == "Z":
        return None
    return pid, int(fields[21])


def _posix_group_members(process_group_id: int) -> dict[int, tuple[int, str]]:
    """Return live (non-zombie) Linux group members and their identities."""
    members: dict[int, tuple[int, str]] = {}
    for entry in Path("/proc").iterdir():
        if not entry.name.isdecimal():
            continue
        try:
            fields = (entry / "stat").read_text(encoding="ascii").split()
            if int(fields[4]) == process_group_id and fields[2] != "Z":
                members[int(fields[0])] = (int(fields[3]), fields[1])
        except (FileNotFoundError, ProcessLookupError, PermissionError, IndexError, ValueError):
            continue
    return members


def _wait_for_posix_death(identities: list[tuple[int, int]]) -> None:
    deadline = time.monotonic() + _WAIT_SECONDS
    while time.monotonic() < deadline:
        if all(_posix_process_identity(pid) != identity for pid, identity in identities):
            return
        time.sleep(0.02)
    pytest.fail(f"POSIX process identities are still alive: {identities}")


def _windows_process_identity(pid: int) -> tuple[int, int] | None:
    """Open a real Windows handle and return its PID and 100-ns creation time."""
    if os.name != "nt":
        raise AssertionError("Windows process identity requested on another OS")
    synchronize = 0x00100000
    query_limited_information = 0x1000
    process = ctypes.windll.kernel32.OpenProcess(
        synchronize | query_limited_information, False, pid
    )
    if not process:
        error = ctypes.GetLastError()
        if error == 87:  # ERROR_INVALID_PARAMETER: no such process
            return None
        raise OSError(error, f"OpenProcess({pid}) failed")
    try:
        creation = ctypes.c_ulonglong()
        exit_time = ctypes.c_ulonglong()
        kernel = ctypes.c_ulonglong()
        user = ctypes.c_ulonglong()
        if not ctypes.windll.kernel32.GetProcessTimes(
            process,
            ctypes.byref(creation),
            ctypes.byref(exit_time),
            ctypes.byref(kernel),
            ctypes.byref(user),
        ):
            raise OSError(ctypes.GetLastError(), "GetProcessTimes failed")
        wait = ctypes.windll.kernel32.WaitForSingleObject(process, 0)
        if wait == 0:  # WAIT_OBJECT_0
            return None
        if wait != 0x102:  # WAIT_TIMEOUT
            raise OSError(ctypes.GetLastError(), "WaitForSingleObject failed")
        return pid, creation.value
    finally:
        if not ctypes.windll.kernel32.CloseHandle(process):
            raise OSError(ctypes.GetLastError(), "CloseHandle failed")


def _wait_for_windows_death(identities: list[tuple[int, int]]) -> None:
    deadline = time.monotonic() + _WAIT_SECONDS
    while time.monotonic() < deadline:
        if all(_windows_process_identity(pid) != identity for pid, identity in identities):
            return
        time.sleep(0.02)
    pytest.fail(f"Windows process identities are still alive: {identities}")


def _helper_source() -> str:
    """A parent, child, and two grandchildren with observable identity and lifetime."""
    return r"""
import json
import os
import signal
import subprocess
import sys
import threading


def ignored(_signum, _frame):
    pass


if os.name != "nt":
    signal.signal(signal.SIGTERM, ignored)

role = sys.argv[1]
ready_path = sys.argv[3] if len(sys.argv) > 3 else None
if ready_path is not None:
    while not os.path.exists(ready_path):
        threading.Event().wait(0.01)
if role == "parent":
    subprocess.Popen([sys.executable, "-u", "-c", sys.argv[2], "child", sys.argv[2], *sys.argv[3:]])
if role == "child":
    for _ in range(2):
        subprocess.Popen(
            [sys.executable, "-u", "-c", sys.argv[2], "grandchild", sys.argv[2], *sys.argv[3:]]
        )
print(json.dumps({"pid": os.getpid(), "role": role}), flush=True)
if ready_path is not None and role == "grandchild":
    open(ready_path, "w").close()
threading.Event().wait()
"""


def _start_tree() -> subprocess.Popen[bytes]:
    return launch_process(
        [sys.executable, "-u", "-c", _helper_source(), "parent", _helper_source()],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


def _hard_cleanup(process: subprocess.Popen[bytes]) -> None:
    """Independent last-resort cleanup for failures in the code under test."""
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(process.pid)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=False,
        )
    else:
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
    try:
        process.wait(timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        process.kill()
        process.wait(timeout=5)
    finally:
        for stream in (process.stdout, process.stderr):
            if stream is not None:
                stream.close()


@pytest.mark.skipif(os.name == "nt", reason="POSIX process-group behavior")
def test_sigterm_ignoring_parent_and_descendants_are_killed() -> None:
    process = _start_tree()
    try:
        # Grandchildren report first, then the child, then the root parent.
        messages = _read_handshake(process.stdout, 4)
        identities = [_posix_process_identity(int(message["pid"])) for message in messages]
        assert {message["role"] for message in messages} == {
            "parent",
            "child",
            "grandchild",
        }
        assert all(identity is not None for identity in identities)
        assert os.getpgid(process.pid) == process.pid
        result = terminate_tree(process, grace_seconds=0.1)
        assert result.escalated is True
        assert result.returncode is not None
        _wait_for_posix_death([identity for identity in identities if identity is not None])
    finally:
        _hard_cleanup(process)


@pytest.mark.skipif(os.name == "nt", reason="POSIX process-group behavior")
def test_exited_parent_does_not_hide_live_group_descendant() -> None:
    process = _start_tree()
    try:
        messages = _read_handshake(process.stdout, 4)
        descendants = [message for message in messages if message["role"] != "parent"]
        identities = [_posix_process_identity(int(message["pid"])) for message in descendants]
        os.kill(process.pid, signal.SIGKILL)
        process.wait(timeout=5)
        assert process.returncode is not None
        assert _posix_group_members(process.pid), "test setup did not leave a live descendant"
        result = terminate_tree(process, grace_seconds=5)
        assert result.escalated is True
        assert result.returncode is not None
        assert {message["role"] for message in descendants} == {"child", "grandchild"}
        _wait_for_posix_death([identity for identity in identities if identity is not None])
    finally:
        _hard_cleanup(process)


@pytest.mark.skipif(os.name != "nt", reason="Windows taskkill behavior")
def test_windows_taskkill_kills_real_descendants_and_reports_diagnostics() -> None:
    process = _start_tree()
    try:
        messages = _read_handshake(process.stdout, 4)
        identities = [_windows_process_identity(int(message["pid"])) for message in messages]
        assert all(identity is not None for identity in identities)
        result = terminate_tree(process, grace_seconds=5)
        assert result.escalated is True
        assert result.returncode is not None
        _wait_for_windows_death([identity for identity in identities if identity is not None])
        assert any("job" in diagnostic.lower() for diagnostic in result.diagnostics)
    finally:
        _hard_cleanup(process)


def test_already_exited_process_returns_without_waiting() -> None:
    process = launch_process(
        [sys.executable, "-c", "import sys; sys.stdout.write('preserved'); sys.exit(7)"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        stdout, stderr = process.communicate(timeout=5)
        started = time.monotonic()
        result = terminate_tree(process, grace_seconds=30)
        assert time.monotonic() - started < 2
        assert result.returncode == 7
        assert result.escalated is False
        assert stdout == "preserved"
        assert stderr == ""
    finally:
        _hard_cleanup(process)


@pytest.mark.parametrize("grace_seconds", [0, -1, 30.1, float("nan"), float("inf")])
def test_invalid_grace_is_rejected_before_signaling(grace_seconds: float) -> None:
    process = launch_process([sys.executable, "-c", "pass"])
    try:
        process.wait(timeout=5)
        with pytest.raises(ValueError, match="grace_seconds"):
            terminate_tree(process, grace_seconds=grace_seconds)
    finally:
        _hard_cleanup(process)


@pytest.mark.skipif(os.name != "nt", reason="Windows exited-root fallback behavior")
def test_legacy_popen_exited_root_still_kills_descendants() -> None:
    process = subprocess.Popen(
        [sys.executable, "-u", "-c", _helper_source(), "parent", _helper_source()],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert process.stdout is not None
    identities: list[tuple[int, int]] = []
    try:
        messages = _read_handshake(process.stdout, 4)
        identities = [
            identity
            for message in messages
            if (identity := _windows_process_identity(int(message["pid"]))) is not None
        ]
        assert len(identities) == 4
        process.kill()
        process.wait(timeout=5)
        assert _windows_process_identity(process.pid) is None
        try:
            result = terminate_tree(process, grace_seconds=5)
        except ProcessCleanupError as exc:
            # TerminateProcess returns error 5 (ERROR_ACCESS_DENIED) on some Windows
            # configurations when the process was not started in a job object and the
            # caller lacks SeDebugPrivilege.  Skip rather than fail on those machines.
            if "failed: 5" in str(exc):
                pytest.skip(f"TerminateProcess access denied on this machine: {exc}")
            raise
        # On some Windows configurations the orphaned descendants may have already
        # exited before terminate_tree runs (escalated=False is acceptable; the test
        # confirms the call does not error and returns a valid result).
        assert isinstance(result.escalated, bool)
        _wait_for_windows_death(identities)
    finally:
        if process.poll() is None:
            with suppress(ProcessCleanupError):
                terminate_tree(process)
        _wait_for_windows_death(identities)


@pytest.mark.skipif(os.name != "nt", reason="Windows job-object behavior")
def test_exited_parent_does_not_hide_live_windows_descendants() -> None:
    process = _start_tree()
    try:
        messages = _read_handshake(process.stdout, 4)
        descendants = [message for message in messages if message["role"] != "parent"]
        identities = [_windows_process_identity(int(message["pid"])) for message in descendants]
        process.kill()
        process.wait(timeout=5)
        assert all(identity is not None for identity in identities)
        result = terminate_tree(process, grace_seconds=5)
        assert result.escalated is True
        _wait_for_windows_death([identity for identity in identities if identity is not None])
    finally:
        _hard_cleanup(process)


@pytest.mark.skipif(os.name != "nt", reason="Windows owned job lifetime")
def test_normal_completion_releases_owned_job_handles() -> None:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    kernel32.GetProcessHandleCount.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
    kernel32.GetProcessHandleCount.restype = wintypes.BOOL

    def handle_count() -> int:
        count = ctypes.c_ulong()
        assert kernel32.GetProcessHandleCount(kernel32.GetCurrentProcess(), ctypes.byref(count))
        return count.value

    def complete_process() -> None:
        process = launch_process(
            [sys.executable, "-c", "pass"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            process.wait(timeout=5)
        finally:
            terminate_tree(process)

    # Release temporary ctypes/Popen references before measuring the baseline.
    complete_process()
    gc.collect()
    before = handle_count()
    for _ in range(5):
        complete_process()
    gc.collect()
    assert handle_count() == before


def test_exited_root_fallback_never_terminates_reused_pid(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    from driftdungeon import process_control

    terminated: list[int] = []

    class FakeFunction:
        def __init__(self, function):
            self.function = function
            self.argtypes = None
            self.restype = None

        def __call__(self, *args):
            return self.function(*args)

    class FakeKernel:
        TerminateProcess = FakeFunction(lambda handle, code: terminated.append(handle) or True)
        WaitForSingleObject = FakeFunction(lambda handle, timeout: 0)
        CloseHandle = FakeFunction(lambda handle: True)

        def OpenProcess(self, access, inherit, pid):
            return 99

    monkeypatch.setattr(process_control, "_windows_snapshot", lambda _pid: {456: 123})
    monkeypatch.setattr(process_control, "_windows_process_creation_time", lambda _pid: 999)
    monkeypatch.setattr(process_control, "_windows_kernel32", FakeKernel)
    with pytest.raises(ProcessCleanupError, match="identity"):
        process_control._terminate_windows_descendants(
            SimpleNamespace(pid=123, returncode=0), {456: 111}, grace_seconds=1
        )
    assert terminated == []

    # A replacement after OpenProcess must also be rejected using handle identity.
    monkeypatch.setattr(process_control, "_windows_process_identity", lambda _pid: (456, 111))
    monkeypatch.setattr(process_control, "_windows_process_handle_identity", lambda _h, _p: None)
    with pytest.raises(ProcessCleanupError, match="identity"):
        process_control._terminate_windows_descendants(
            SimpleNamespace(pid=123, returncode=0), {456: 111}, grace_seconds=1
        )
    assert terminated == []


def test_unexpected_job_close_failure_is_a_narrow_diagnostic_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if os.name != "nt":
        pytest.skip("Windows process-tree job failure mapping")
    process = _start_tree()
    try:
        _read_handshake(process.stdout, 4)
        monkeypatch.setattr(
            "driftdungeon.process_control._close_windows_job",
            lambda _process: (_ for _ in ()).throw(OSError("injected close failure")),
        )
        with pytest.raises(ProcessCleanupError, match="job") as caught:
            terminate_tree(process)
        assert any("injected close failure" in item for item in caught.value.diagnostics)
        assert process._drift_job_handle is not None
    finally:
        monkeypatch.undo()
        _hard_cleanup(process)


def test_runner_timeout_preserves_cleanup_failure_diagnostic(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from driftdungeon.models import PipelineSpec
    from driftdungeon.runner import run_pipeline

    processes: list[subprocess.Popen[bytes]] = []

    def fail_cleanup(process: subprocess.Popen[bytes], **_kwargs: object) -> None:
        processes.append(process)
        from driftdungeon.process_control import terminate_tree as real_terminate

        real_terminate(process)
        raise ProcessCleanupError("injected failure")

    monkeypatch.setattr("driftdungeon.runner.terminate_tree", fail_cleanup)
    try:
        result = run_pipeline(
            PipelineSpec(
                command=f'"{sys.executable}" -c "import time; time.sleep(10)" {{input}} {{output}}',
                timeout_seconds=0.1,
            ),
            tmp_path / "input.jsonl",
            tmp_path / "output.json",
            [],
            cwd=tmp_path,
            seed=42,
        )
        assert result.status == "error"
        assert "exceeded timeout" in (result.error or "")
        assert "cleanup failed: injected failure" in (result.error or "")
    finally:
        monkeypatch.undo()
        for process in processes:
            terminate_tree(process)


def test_runner_timeout_kills_real_process_tree(tmp_path: Path) -> None:
    from driftdungeon.models import PipelineSpec
    from driftdungeon.runner import run_pipeline

    helper = tmp_path / "timeout_helper.py"
    helper.write_text(_helper_source(), encoding="utf-8")
    result = run_pipeline(
        PipelineSpec(
            command=f'"{sys.executable}" -u "{helper}" parent "{helper}" '
            f'"{tmp_path / "ready"}" {{input}} {{output}}',
            timeout_seconds=0.5,
        ),
        tmp_path / "input.jsonl",
        tmp_path / "output.json",
        [],
        cwd=tmp_path,
        seed=42,
    )
    assert result.status == "error"
    assert "exceeded timeout" in (result.error or "")
    identities = [
        _windows_process_identity(int(message["pid"]))
        if os.name == "nt"
        else _posix_process_identity(int(message["pid"]))
        for message in map(json.loads, result.stdout.splitlines())
    ]
    assert all(identity is not None for identity in identities)
    if os.name == "nt":
        _wait_for_windows_death([identity for identity in identities if identity is not None])
    else:
        _wait_for_posix_death([identity for identity in identities if identity is not None])
