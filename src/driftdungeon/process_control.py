"""Launch and reliably terminate subprocess trees without owning their output streams.

``launch_process`` is a convenience wrapper with the same isolation options the
pipeline runner already uses. ``terminate_tree`` also accepts an existing Popen,
provided it was started in a new POSIX session or Windows process group.

The caller retains ownership of stdout/stderr and of the original timeout error.
A cleanup failure is reported separately as ``ProcessCleanupError``.
"""

from __future__ import annotations

import ctypes
import math
import os
import signal
import struct
import subprocess
import time
from ctypes import wintypes
from dataclasses import dataclass
from typing import Any

DEFAULT_TERMINATION_GRACE_SECONDS = 5.0
MAX_TERMINATION_GRACE_SECONDS = 30.0
_POLL_INTERVAL_SECONDS = 0.05
_POST_KILL_TIMEOUT_SECONDS = 5.0
_TASKKILL_TIMEOUT_SECONDS = 10.0


@dataclass(frozen=True, slots=True)
class TerminationResult:
    """Observable cleanup outcome; pipeline output remains in the caller's streams."""

    returncode: int | None
    escalated: bool
    diagnostics: tuple[str, ...] = ()


class _WindowsPopen(subprocess.Popen[Any]):
    """Retain the initial thread long enough to resume a suspended process."""

    if os.name == "nt":

        def _execute_child(self, *args: Any, **kwargs: Any) -> None:
            original = subprocess._winapi.CreateProcess

            def create_process(*process_args: Any) -> tuple[int, int, int, int]:
                process_handle, thread_handle, pid, tid = original(*process_args)
                self._drift_thread_handle = subprocess._winapi.DuplicateHandle(
                    subprocess._winapi.GetCurrentProcess(),
                    thread_handle,
                    subprocess._winapi.GetCurrentProcess(),
                    0,
                    False,
                    subprocess._winapi.DUPLICATE_SAME_ACCESS,
                )
                return process_handle, thread_handle, pid, tid

            subprocess._winapi.CreateProcess = create_process
            try:
                super()._execute_child(*args, **kwargs)
            finally:
                subprocess._winapi.CreateProcess = original

        def poll(self) -> int | None:
            result = super().poll()
            self._release_empty_job()
            return result

        def _wait(self, timeout: int | None = None) -> int:
            try:
                return super()._wait(timeout)
            finally:
                self._release_empty_job()

        def _release_empty_job(self) -> None:
            """Release the job once normal completion leaves no tracked descendants."""
            job = getattr(self, "_drift_job_handle", None)
            if self.returncode is None or job is None:
                return
            # Preserve ownership on inspection/close failure for explicit cleanup.
            if not _windows_job_processes(job):
                _close_windows_job(self)


class ProcessCleanupError(RuntimeError):
    """A failure to inspect or terminate a tree, with safe diagnostic text."""

    def __init__(
        self,
        message: str,
        *,
        diagnostics: tuple[str, ...] = (),
        result: TerminationResult | None = None,
    ) -> None:
        super().__init__(message)
        self.diagnostics = diagnostics
        self.result = result or TerminationResult(
            returncode=None, escalated=False, diagnostics=diagnostics
        )


def launch_process(*args: Any, **kwargs: Any) -> subprocess.Popen[Any]:
    """Start a process as leader of an isolated process group.

    Popen's stdout, stderr, stdin, text, encoding, cwd, and environment options
    pass through unchanged. Group-creation options are intentionally not
    overrideable: termination safety depends on this launch invariant.
    """
    if "creationflags" in kwargs or "start_new_session" in kwargs:
        raise ValueError("process-group options are managed by launch_process")
    if os.name != "nt":
        kwargs["start_new_session"] = True
        return subprocess.Popen(*args, **kwargs)
    kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | 0x00000004
    job = _create_windows_job()
    kernel32 = _windows_kernel32()
    kernel32.ResumeThread.argtypes = [wintypes.HANDLE]
    kernel32.ResumeThread.restype = wintypes.DWORD
    kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    process: subprocess.Popen[Any] | None = None
    try:
        process = _WindowsPopen(*args, **kwargs)
        thread = process._drift_thread_handle
        try:
            _assign_windows_job(job, process)
            if kernel32.ResumeThread(thread) == -1:
                raise OSError(ctypes.get_last_error(), "ResumeThread failed")
            return process
        except OSError as exc:
            kernel32.TerminateProcess(process._handle, 1)
            try:
                process.wait(timeout=5)
                _close_windows_job(process)
            except OSError:
                # Preserve the containment/resume failure; the job is kill-on-close.
                pass
            raise OSError(f"Could not contain Windows process tree in a job: {exc}") from exc
        finally:
            kernel32.CloseHandle(thread)
    finally:
        # Only the Popen-owned duplicate remains after successful startup.
        kernel32.CloseHandle(job)


def terminate_tree(
    process: subprocess.Popen[Any],
    grace_seconds: float = DEFAULT_TERMINATION_GRACE_SECONDS,
) -> TerminationResult:
    """Terminate a process tree and wait until its observable members are gone.

    POSIX sends SIGTERM to the whole group, allows ``grace_seconds`` for exit,
    then SIGKILLs the same group and performs a second bounded liveness check.
    Windows uses a kill-on-close job for roots launched by ``launch_process``,
    verifies tracked job members, and retains a native inspection/taskkill fallback
    for externally constructed ``Popen`` objects.

    Raises:
        ValueError: if ``grace_seconds`` is not in the supported (0, 30] range.
        ProcessCleanupError: if inspection, signaling, or confirmed cleanup fails.
    """
    if (
        isinstance(grace_seconds, bool)
        or not isinstance(grace_seconds, int | float)
        or not math.isfinite(grace_seconds)
        or not 0 < grace_seconds <= MAX_TERMINATION_GRACE_SECONDS
    ):
        raise ValueError(
            f"grace_seconds must be finite and in (0, {MAX_TERMINATION_GRACE_SECONDS:g}]"
        )
    if os.name == "nt":
        return _terminate_windows(process, float(grace_seconds))
    return _terminate_posix(process, float(grace_seconds))


def _cleanup_error(
    message: str,
    process: subprocess.Popen[Any],
    *,
    escalated: bool = False,
    diagnostics: tuple[str, ...] = (),
) -> ProcessCleanupError:
    return ProcessCleanupError(
        message,
        diagnostics=diagnostics,
        result=TerminationResult(process.returncode, escalated, diagnostics),
    )


def _wait_for_parent(process: subprocess.Popen[Any], timeout: float) -> int:
    try:
        return process.wait(timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise _cleanup_error(f"Could not reap process {process.pid}: {exc}", process) from exc


def _posix_group_exists(process_group_id: int, process: subprocess.Popen[Any]) -> bool:
    try:
        os.killpg(process_group_id, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        # A visible but inaccessible member is still live. Inability to signal
        # it must be reported rather than misclassified as successful cleanup.
        return True
    except OSError as exc:
        raise _cleanup_error(
            f"Could not inspect process group {process_group_id}: {exc}", process
        ) from exc
    return True


def _posix_group_has_live_members(process_group_id: int, process: subprocess.Popen[Any]) -> bool:
    """Use Linux /proc to exclude zombies; retain killpg probing elsewhere."""
    if not os.path.isdir("/proc"):
        return _posix_group_exists(process_group_id, process)
    try:
        entries = os.scandir("/proc")
    except OSError as exc:
        raise _cleanup_error(f"Could not inspect /proc for process group: {exc}", process) from exc
    with entries:
        for entry in entries:
            if not entry.name.isdecimal():
                continue
            try:
                with open(f"/proc/{entry.name}/stat", encoding="ascii") as handle:
                    fields = handle.read().split()
                if int(fields[4]) == process_group_id and fields[2] != "Z":
                    return True
            except FileNotFoundError:
                continue
            except PermissionError as exc:
                raise _cleanup_error(
                    f"Permission denied inspecting descendant PID {entry.name}: {exc}", process
                ) from exc
            except (IndexError, ValueError, OSError) as exc:
                raise _cleanup_error(
                    f"Could not inspect descendant PID {entry.name}: {exc}", process
                ) from exc
    return False


def _assert_posix_group_leader(process: subprocess.Popen[Any]) -> None:
    """Do not risk killing the caller's own group for an unsuitable Popen."""
    try:
        process_group_id = os.getpgid(process.pid)
    except ProcessLookupError:
        return
    except OSError as exc:
        raise _cleanup_error(f"Could not inspect process {process.pid}: {exc}", process) from exc
    if process_group_id != process.pid:
        raise _cleanup_error(
            f"Refusing to signal process {process.pid}: it is running in process group "
            f"{process_group_id}, not its own group; use launch_process or start_new_session=True",
            process,
        )


def _posix_tree_is_alive(process: subprocess.Popen[Any]) -> bool:
    try:
        parent_is_running = process.poll() is None
    except OSError as exc:
        raise _cleanup_error(f"Could not poll process {process.pid}: {exc}", process) from exc
    if parent_is_running:
        _assert_posix_group_leader(process)
    # The PID is the PGID by the launch contract. Zombies are not running work
    # and their unreaped entries must not force an unnecessary SIGKILL.
    return parent_is_running or _posix_group_has_live_members(process.pid, process)


def _signal_posix_group(
    process: subprocess.Popen[Any], sig: signal.Signals, diagnostics: list[str]
) -> None:
    name = sig.name
    try:
        os.killpg(process.pid, sig)
    except ProcessLookupError:
        diagnostics.append(f"{name}: process group {process.pid} exited before delivery")
        return
    except PermissionError as exc:
        raise _cleanup_error(
            f"Permission denied sending {name} to process group {process.pid}",
            process,
            escalated=sig == signal.SIGKILL,
            diagnostics=tuple(diagnostics),
        ) from exc
    except OSError as exc:
        raise _cleanup_error(
            f"Could not send {name} to process group {process.pid}: {exc}",
            process,
            escalated=sig == signal.SIGKILL,
            diagnostics=tuple(diagnostics),
        ) from exc
    diagnostics.append(f"sent {name} to process group {process.pid}")


def _wait_for_posix_death(process: subprocess.Popen[Any], timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while True:
        if not _posix_tree_is_alive(process):
            return True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(_POLL_INTERVAL_SECONDS, remaining))


def _terminate_posix(process: subprocess.Popen[Any], grace_seconds: float) -> TerminationResult:
    diagnostics: list[str] = []
    try:
        parent_is_running = process.poll() is None
    except OSError as exc:
        raise _cleanup_error(f"Could not poll process {process.pid}: {exc}", process) from exc
    if parent_is_running:
        _assert_posix_group_leader(process)
    if not _posix_tree_is_alive(process):
        return TerminationResult(_wait_for_parent(process, _POST_KILL_TIMEOUT_SECONDS), False)

    _signal_posix_group(process, signal.SIGTERM, diagnostics)
    if _wait_for_posix_death(process, grace_seconds):
        return TerminationResult(process.returncode, False, tuple(diagnostics))

    diagnostics.append(f"process group {process.pid} survived its {grace_seconds:g}s grace period")
    _signal_posix_group(process, signal.SIGKILL, diagnostics)
    if _wait_for_posix_death(process, _POST_KILL_TIMEOUT_SECONDS):
        return TerminationResult(process.returncode, True, tuple(diagnostics))

    diagnostics.append(f"process group {process.pid} still exists after SIGKILL")
    raise _cleanup_error(
        f"Process group {process.pid} did not exit after SIGKILL",
        process,
        escalated=True,
        diagnostics=tuple(diagnostics),
    )


def _windows_kernel32() -> ctypes.WinDLL:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    file_time_pointer = ctypes.POINTER(wintypes.FILETIME)
    kernel32.GetProcessTimes.argtypes = [
        wintypes.HANDLE,
        file_time_pointer,
        file_time_pointer,
        file_time_pointer,
        file_time_pointer,
    ]
    kernel32.GetProcessTimes.restype = wintypes.BOOL
    return kernel32


def _windows_process_creation_time(pid: int) -> int | None:
    """Return creation time only while this exact Windows process is still running."""
    kernel32 = _windows_kernel32()
    handle = kernel32.OpenProcess(0x00100000 | 0x1000, False, pid)  # SYNCHRONIZE | QUERY_LIMITED
    if not handle:
        error = ctypes.get_last_error()
        if error == 87:  # ERROR_INVALID_PARAMETER: the process does not exist
            return None
        raise OSError(error, f"OpenProcess({pid}) failed")
    try:
        creation = wintypes.FILETIME()
        exit_time = wintypes.FILETIME()
        kernel_time = wintypes.FILETIME()
        user_time = wintypes.FILETIME()
        if not kernel32.GetProcessTimes(
            handle,
            ctypes.byref(creation),
            ctypes.byref(exit_time),
            ctypes.byref(kernel_time),
            ctypes.byref(user_time),
        ):
            raise OSError(ctypes.get_last_error(), f"GetProcessTimes({pid}) failed")
        wait_result = kernel32.WaitForSingleObject(handle, 0)
        if wait_result == 0:  # WAIT_OBJECT_0: the handle refers to a dead process
            return None
        if wait_result != 0x102:  # WAIT_TIMEOUT
            raise OSError(ctypes.get_last_error(), f"WaitForSingleObject({pid}) failed")
        return (creation.dwHighDateTime << 32) | creation.dwLowDateTime
    finally:
        if not kernel32.CloseHandle(handle):
            raise OSError(ctypes.get_last_error(), f"CloseHandle({pid}) failed")


def _output_text(value: str | bytes | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        value = value.decode("utf-8", "replace")
    return value.strip()[-4000:]


def _taskkill_diagnostic(completed: subprocess.CompletedProcess[str]) -> str:
    stdout = _output_text(completed.stdout)
    stderr = _output_text(completed.stderr)
    details = "; ".join(
        part
        for part in (f"stdout: {stdout}" if stdout else "", f"stderr: {stderr}" if stderr else "")
        if part
    )
    return f"taskkill exit {completed.returncode}" + (f" ({details})" if details else "")


def _taskkill_was_not_found(completed: subprocess.CompletedProcess[str]) -> bool:
    output = f"{_output_text(completed.stdout)} {_output_text(completed.stderr)}".lower()
    # Exit 128 is taskkill's observed not-found result. Text handles localized
    # installations that return 1. Permission and other failures never pass here.
    not_found_messages = (
        "not found",
        "no running instance",
        "não encontrado",
        "não foi encontrado",
        "nenhuma tarefa",
        "nicht gefunden",
        "no se encontr",
        "introuvable",
        "не найден",
        "找不到",
        "見つかりません",
        "찾을 수 없",
    )
    return completed.returncode == 128 or any(message in output for message in not_found_messages)


def _windows_snapshot(root_pid: int) -> dict[int, int | None]:
    """Read the native Toolhelp parent graph as {PID: PPID}.

    Windows has no standard process-tree handle. A bounded snapshot supplements
    taskkill's checked tree operation and the root's native handle verification.
    """

    class ProcessEntry(ctypes.Structure):
        _fields_ = [
            ("size", wintypes.DWORD),
            ("usage", wintypes.DWORD),
            ("pid", wintypes.DWORD),
            ("heap", ctypes.POINTER(ctypes.c_ulong)),
            ("module", wintypes.DWORD),
            ("threads", wintypes.DWORD),
            ("parent_pid", wintypes.DWORD),
            ("base_priority", ctypes.c_long),
            ("flags", wintypes.DWORD),
            ("executable", wintypes.WCHAR * 260),
        ]

    kernel32 = _windows_kernel32()
    kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessEntry)]
    kernel32.Process32FirstW.restype = wintypes.BOOL
    kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessEntry)]
    kernel32.Process32NextW.restype = wintypes.BOOL
    kernel32.SetLastError(0)
    snapshot = kernel32.CreateToolhelp32Snapshot(0x00000002, 0)  # TH32CS_SNAPPROCESS
    invalid_handle = ctypes.c_void_p(-1).value
    if not snapshot or snapshot == invalid_handle:
        raise OSError(ctypes.get_last_error(), "CreateToolhelp32Snapshot failed")
    try:
        entry = ProcessEntry()
        entry.size = ctypes.sizeof(entry)
        parents: dict[int, int | None] = {}
        kernel32.SetLastError(0)
        if not kernel32.Process32FirstW(snapshot, ctypes.byref(entry)):
            error = ctypes.get_last_error()
            if error == 18:  # ERROR_NO_MORE_FILES
                return {}
            raise OSError(error, "Process32FirstW failed")
        while True:
            parents[int(entry.pid)] = int(entry.parent_pid)
            kernel32.SetLastError(0)
            if kernel32.Process32NextW(snapshot, ctypes.byref(entry)):
                continue
            error = ctypes.get_last_error()
            if error == 18:
                break
            raise OSError(error, "Process32NextW failed")
        return parents
    finally:
        if not kernel32.CloseHandle(snapshot):
            raise OSError(ctypes.get_last_error(), "CloseHandle(snapshot) failed")


def _windows_descendant_pids(root_pid: int, parents: dict[int, int | None]) -> set[int]:
    children: dict[int, list[int]] = {}
    for pid, parent_pid in parents.items():
        if parent_pid is not None:
            children.setdefault(parent_pid, []).append(pid)
    descendants: set[int] = set()
    pending = list(children.get(root_pid, []))
    while pending:
        pid = pending.pop()
        if pid == root_pid or pid in descendants:
            continue
        descendants.add(pid)
        pending.extend(children.get(pid, []))
    return descendants


def _windows_tree_pids(root_pid: int) -> set[int]:
    return _windows_descendant_pids(root_pid, _windows_snapshot(root_pid))


def _wait_for_windows_tree_death(root_pid: int, known_pids: set[int], timeout: float) -> set[int]:
    """Return still-live snapshot members, including identities from before taskkill."""
    deadline = time.monotonic() + timeout
    while True:
        parents = _windows_snapshot(root_pid)
        live = {pid for pid in known_pids if pid in parents}
        live.update(_windows_descendant_pids(root_pid, parents))
        if not live:
            return set()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return live
        time.sleep(min(_POLL_INTERVAL_SECONDS, remaining))


def _run_taskkill(process: subprocess.Popen[Any], grace_seconds: float) -> list[str]:
    command = ["taskkill", "/F", "/T", "/PID", str(process.pid)]
    diagnostics: list[str] = []
    try:
        completed = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=_TASKKILL_TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        diagnostics.extend(
            part
            for part in (
                f"taskkill timed out after {_TASKKILL_TIMEOUT_SECONDS:g}s",
                f"taskkill stdout: {_output_text(exc.stdout)}" if exc.stdout else "",
                f"taskkill stderr: {_output_text(exc.stderr)}" if exc.stderr else "",
            )
            if part
        )
        # This is a root-only fallback: once the root is gone, taskkill cannot
        # rediscover its descendants. The subsequent root probe remains mandatory.
        try:
            process.kill()
            process.wait(timeout=grace_seconds)
        except (OSError, subprocess.TimeoutExpired) as kill_exc:
            diagnostics.append(f"root fallback after taskkill timeout failed: {kill_exc}")
        raise _cleanup_error(
            f"taskkill timed out while terminating process tree {process.pid}",
            process,
            escalated=True,
            diagnostics=tuple(diagnostics),
        ) from exc
    except OSError as exc:
        raise _cleanup_error(
            f"Could not start taskkill for process tree {process.pid}: {exc}",
            process,
            escalated=True,
            diagnostics=tuple(diagnostics),
        ) from exc

    diagnostic = _taskkill_diagnostic(completed)
    if completed.returncode != 0 and not _taskkill_was_not_found(completed):
        diagnostics.append(diagnostic)
        raise _cleanup_error(
            f"taskkill failed for process tree {process.pid}: {diagnostic}",
            process,
            escalated=True,
            diagnostics=tuple(diagnostics),
        )
    if _taskkill_was_not_found(completed):
        diagnostics.append(f"process tree already absent ({diagnostic})")
    else:
        diagnostics.append(diagnostic)
    return diagnostics


def _create_windows_job() -> int:
    """Create a kill-on-close job; it also kills orphaned descendants."""
    kernel32 = _windows_kernel32()
    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.SetInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    kernel32.SetInformationJobObject.restype = wintypes.BOOL

    class IoCounters(ctypes.Structure):
        _fields_ = [
            (name, ctypes.c_ulonglong)
            for name in ("reads", "writes", "other", "read_bytes", "write_bytes", "other_bytes")
        ]

    class BasicLimit(ctypes.Structure):
        _fields_ = [
            ("process_time_limit", ctypes.c_longlong),
            ("job_time_limit", ctypes.c_longlong),
            ("limit_flags", wintypes.DWORD),
            ("minimum_working_set", ctypes.c_size_t),
            ("maximum_working_set", ctypes.c_size_t),
            ("active_process_limit", wintypes.DWORD),
            ("affinity", ctypes.c_size_t),
            ("priority_class", wintypes.DWORD),
            ("scheduling_class", wintypes.DWORD),
        ]

    class ExtendedLimit(ctypes.Structure):
        _fields_ = [
            ("basic", BasicLimit),
            ("io", IoCounters),
            ("process_memory", ctypes.c_size_t),
            ("job_memory", ctypes.c_size_t),
            ("peak_process_memory", ctypes.c_size_t),
            ("peak_job_memory", ctypes.c_size_t),
        ]

    handle = kernel32.CreateJobObjectW(None, None)
    if not handle:
        raise OSError(ctypes.get_last_error(), "CreateJobObjectW failed")
    try:
        limits = ExtendedLimit()
        # Prevent a child from silently escaping the lifetime containment.
        limits.basic.limit_flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not kernel32.SetInformationJobObject(
            handle,
            9,
            ctypes.byref(limits),
            ctypes.sizeof(limits),  # ExtendedLimitInformation
        ):
            raise OSError(ctypes.get_last_error(), "SetInformationJobObject failed")
        return handle
    except OSError:
        kernel32.CloseHandle(handle)
        raise


def _assign_windows_job(job: int, process: subprocess.Popen[Any]) -> int:
    kernel32 = _windows_kernel32()
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    if not kernel32.AssignProcessToJobObject(job, process._handle):
        raise OSError(ctypes.get_last_error(), "AssignProcessToJobObject failed")
    process._drift_job_handle = subprocess._winapi.DuplicateHandle(
        subprocess._winapi.GetCurrentProcess(),
        job,
        subprocess._winapi.GetCurrentProcess(),
        0,
        False,
        subprocess._winapi.DUPLICATE_SAME_ACCESS,
    )
    return process._drift_job_handle


def _windows_job_processes(job: int) -> set[int]:
    """Snapshot PIDs assigned to a job, including descendants of an exited root."""
    kernel32 = _windows_kernel32()
    kernel32.QueryInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel32.QueryInformationJobObject.restype = wintypes.BOOL
    # JobObjectBasicProcessIdList: NumberOfAssignedProcesses, NumberOfProcessIdsInList.
    capacity = 4096
    buffer = (ctypes.c_byte * (8 + capacity * ctypes.sizeof(ctypes.c_size_t)))()
    needed = wintypes.DWORD()
    if not kernel32.QueryInformationJobObject(
        job, 3, buffer, ctypes.sizeof(buffer), ctypes.byref(needed)
    ):
        raise OSError(ctypes.get_last_error(), "QueryInformationJobObject failed")
    assigned, returned = struct.unpack_from("=II", buffer)
    if assigned > capacity or returned > capacity:
        raise OSError("Windows process-tree job exceeds the bounded inspection capacity")
    return {
        pid
        for index in range(returned)
        if (
            pid := ctypes.c_size_t.from_buffer(
                buffer, 8 + index * ctypes.sizeof(ctypes.c_size_t)
            ).value
        )
    }


def _windows_process_identity(pid: int) -> tuple[int, int] | None:
    creation_time = _windows_process_creation_time(pid)
    return None if creation_time is None else (pid, creation_time)


def _windows_process_handle_identity(handle: int, pid: int) -> tuple[int, int] | None:
    """Read identity from an already-open handle; the caller retains ownership."""
    kernel32 = _windows_kernel32()
    creation = wintypes.FILETIME()
    exit_time = wintypes.FILETIME()
    kernel_time = wintypes.FILETIME()
    user_time = wintypes.FILETIME()
    if not kernel32.GetProcessTimes(
        handle,
        ctypes.byref(creation),
        ctypes.byref(exit_time),
        ctypes.byref(kernel_time),
        ctypes.byref(user_time),
    ):
        raise OSError(ctypes.get_last_error(), f"GetProcessTimes({pid}) failed")
    if kernel32.WaitForSingleObject(handle, 0) == 0:
        return None
    return pid, (creation.dwHighDateTime << 32) | creation.dwLowDateTime


def _terminate_windows_descendants(
    process: subprocess.Popen[Any], identities: dict[int, int | None], grace_seconds: float
) -> None:
    """Terminate native descendants whose externally-created root already exited.

    A Popen retains the root's parent PID, so Toolhelp still identifies direct
    children after the root dies. Live process handles are opened before any
    termination, and creation times are retained to reject PID reuse.
    """
    kernel32 = _windows_kernel32()
    kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel32.TerminateProcess.restype = wintypes.BOOL
    children = {
        pid for pid, parent in _windows_snapshot(process.pid).items() if parent == process.pid
    }
    candidates = sorted(children) + sorted(set(identities) - children)
    deadline = time.monotonic() + grace_seconds
    pending = dict(identities)
    for pid in candidates:
        expected_identity = pending.get(pid)
        if expected_identity is None:
            continue
        current_identity = _windows_process_identity(pid)
        if current_identity is None:
            pending.pop(pid)
            continue
        if current_identity != (pid, expected_identity):
            raise _cleanup_error(
                f"Descendant {pid} identity changed from creation time {expected_identity} "
                f"to {current_identity[1]}; refusing to terminate a reused PID",
                process,
            )
        handle = kernel32.OpenProcess(0x0001 | 0x00100000 | 0x1000, False, pid)
        if not handle:
            error = ctypes.get_last_error()
            if error == 87:
                pending.pop(pid)
                continue
            raise _cleanup_error(f"Could not open descendant {pid}: {error}", process)
        try:
            # Re-read identity from the termination-capable handle, not just PID.
            handle_identity = _windows_process_handle_identity(handle, pid)
            if handle_identity != (pid, expected_identity):
                raise _cleanup_error(
                    f"Descendant {pid} identity changed before termination; refusing reused PID",
                    process,
                )
            if not kernel32.TerminateProcess(handle, 1):
                raise _cleanup_error(
                    f"TerminateProcess({pid}) failed: {ctypes.get_last_error()}", process
                )
            if kernel32.WaitForSingleObject(handle, max(1, int(grace_seconds * 1000))) != 0:
                raise _cleanup_error(f"Descendant {pid} did not exit after termination", process)
        finally:
            if not kernel32.CloseHandle(handle):
                raise _cleanup_error(f"CloseHandle({pid}) failed", process)
        pending.pop(pid)
    while pending:
        if time.monotonic() >= deadline:
            raise _cleanup_error(f"Windows descendants remain alive: {sorted(pending)}", process)
        pending = {
            pid: identity
            for pid, identity in pending.items()
            if _windows_process_identity(pid) == (pid, identity)
        }
        if pending:
            time.sleep(_POLL_INTERVAL_SECONDS)


def _close_windows_job(process: subprocess.Popen[Any]) -> None:
    handle = getattr(process, "_drift_job_handle", None)
    if handle is None:
        return
    process._drift_job_handle = None
    if not _windows_kernel32().CloseHandle(handle):
        process._drift_job_handle = handle
        raise OSError(ctypes.get_last_error(), "CloseHandle(process job) failed")


def _terminate_windows(process: subprocess.Popen[Any], grace_seconds: float) -> TerminationResult:
    diagnostics: list[str] = []
    job = getattr(process, "_drift_job_handle", None)
    if job is not None:
        try:
            tracked = _windows_job_processes(job)
        except OSError as exc:
            raise _cleanup_error(
                f"Could not inspect Windows process-tree job {process.pid}: {exc}", process
            ) from exc
        if not tracked:
            try:
                _close_windows_job(process)
            except OSError as exc:
                raise _cleanup_error(f"Could not close empty Windows job: {exc}", process) from exc
            return TerminationResult(process.returncode, False)
        diagnostics.append(
            f"closing Windows kill-on-close job with {len(tracked)} tracked processes"
        )
        try:
            _close_windows_job(process)
            deadline = time.monotonic() + grace_seconds
            while survivors := {
                pid for pid in tracked if _windows_process_creation_time(pid) is not None
            }:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise ProcessCleanupError(
                        f"Windows job descendants remain alive: {sorted(survivors)}"
                    )
                time.sleep(min(_POLL_INTERVAL_SECONDS, remaining))
            process.wait(timeout=max(0.001, deadline - time.monotonic()))
        except (OSError, subprocess.TimeoutExpired, ProcessCleanupError) as exc:
            diagnostics.append(f"Windows process-tree job termination failed: {exc}")
            raise _cleanup_error(
                f"Could not terminate Windows process-tree job {process.pid}: {exc}",
                process,
                escalated=True,
                diagnostics=tuple(diagnostics),
            ) from exc
        return TerminationResult(process.returncode, True, tuple(diagnostics))
    else:
        diagnostics.append("legacy Popen has no process-tree job; using native tree inspection")
    try:
        snapshot = _windows_snapshot(process.pid)
        tracked_pids = _windows_descendant_pids(process.pid, snapshot)
        if process.poll() is None:
            tracked_pids.add(process.pid)
        tracked_identities = {pid: _windows_process_creation_time(pid) for pid in tracked_pids}
    except OSError as exc:
        raise _cleanup_error(
            f"Could not inspect process tree {process.pid}: {exc}", process
        ) from exc
    if not tracked_identities:
        return TerminationResult(process.returncode, False)
    if process.returncode is not None:
        try:
            _terminate_windows_descendants(process, tracked_identities, grace_seconds)
        except ProcessCleanupError:
            raise
        diagnostics.append("terminated descendants of an exited legacy Popen root")
        return TerminationResult(process.returncode, True, tuple(diagnostics))

    diagnostics.extend(_run_taskkill(process, grace_seconds))
    try:
        process.wait(timeout=grace_seconds)
    except subprocess.TimeoutExpired:
        diagnostics.append(f"root process {process.pid} did not exit within {grace_seconds:g}s")
    except OSError as exc:
        diagnostics.append(f"could not reap root process {process.pid}: {exc}")

    try:
        still_running = _windows_process_creation_time(process.pid) is not None
        survivors = _wait_for_windows_tree_death(
            process.pid, set(tracked_identities), grace_seconds
        )
    except OSError as exc:
        diagnostics.append(f"post-taskkill process-tree verification failed: {exc}")
        raise _cleanup_error(
            f"Could not verify termination of process tree {process.pid}: {exc}",
            process,
            escalated=True,
            diagnostics=tuple(diagnostics),
        ) from exc
    still_running = still_running or bool(survivors)
    if still_running or process.returncode is None:
        diagnostics.append(
            f"process tree {process.pid} remains alive after taskkill; "
            f"snapshot PIDs: {sorted(survivors)}"
        )
        raise _cleanup_error(
            f"Process tree {process.pid} could not be confirmed dead after taskkill",
            process,
            escalated=True,
            diagnostics=tuple(diagnostics),
        )
    return TerminationResult(process.returncode, True, tuple(diagnostics))
