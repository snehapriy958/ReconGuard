"""Timeout helpers that terminate benchmark process trees, not only parents."""
from __future__ import annotations

import os
import signal
import subprocess
import time
from pathlib import Path
from typing import IO, Mapping, Sequence

_WINDOWS_JOBS: dict[int, int] = {}


def _create_windows_kill_job(process: subprocess.Popen) -> int | None:
    """Assign a just-started process to a kill-on-close Windows Job Object."""
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes

    class IO_COUNTERS(ctypes.Structure):
        _fields_ = [(name, ctypes.c_ulonglong) for name in (
            "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
            "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    class BASIC_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong),
                    ("PerJobUserTimeLimit", ctypes.c_longlong),
                    ("LimitFlags", wintypes.DWORD),
                    ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t),
                    ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", BASIC_LIMIT_INFORMATION),
                    ("IoInfo", IO_COUNTERS),
                    ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int,
                                                  ctypes.c_void_p, wintypes.DWORD]
    kernel32.SetInformationJobObject.restype = wintypes.BOOL
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    handle = kernel32.CreateJobObjectW(None, None)
    if not handle:
        return None
    info = EXTENDED_LIMIT_INFORMATION()
    info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    ok = kernel32.SetInformationJobObject(
        handle, 9, ctypes.byref(info), ctypes.sizeof(info))
    if ok:
        ok = kernel32.AssignProcessToJobObject(handle, wintypes.HANDLE(process._handle))
    if not ok:
        kernel32.CloseHandle(handle)
        return None
    _WINDOWS_JOBS[process.pid] = int(handle)
    return int(handle)


def _close_windows_job(process: subprocess.Popen) -> bool:
    handle = _WINDOWS_JOBS.pop(process.pid, None)
    if handle is None:
        return False
    import ctypes
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    return bool(kernel32.CloseHandle(ctypes.c_void_p(handle)))


class ProcessTreeTimeout(TimeoutError):
    def __init__(self, command: Sequence[str], timeout_seconds: float,
                 elapsed_seconds: float, tree_terminated: bool):
        self.command = list(command)
        self.timeout_seconds = float(timeout_seconds)
        self.elapsed_seconds = float(elapsed_seconds)
        self.tree_terminated = bool(tree_terminated)
        super().__init__(f"Command exceeded {timeout_seconds}s; elapsed={elapsed_seconds:.3f}s; "
                         f"process_tree_terminated={tree_terminated}")


def terminate_process_tree(process: subprocess.Popen, grace_seconds: float = 10.0) -> bool:
    """Kill a process and descendants; return whether termination was confirmed."""
    if process.poll() is not None:
        return True
    try:
        if os.name == "nt":
            if _close_windows_job(process):
                process.wait(timeout=grace_seconds)
                return True
            killer = subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=grace_seconds, check=False,
            )
            tree_kill_succeeded = killer.returncode == 0
            if process.poll() is None:
                process.kill()
            process.wait(timeout=grace_seconds)
            return tree_kill_succeeded
        os.killpg(process.pid, signal.SIGKILL)
        process.wait(timeout=grace_seconds)
        return True
    except (OSError, subprocess.TimeoutExpired):
        try:
            process.kill()
            process.wait(timeout=grace_seconds)
            return process.poll() is not None
        except (OSError, subprocess.TimeoutExpired):
            return False


def run_with_timeout(command: Sequence[str], *, cwd: str | Path,
                     env: Mapping[str, str] | None = None, timeout_seconds: float,
                     stdout: IO[str] | int | None = None, check: bool = False,
                     grace_seconds: float = 10.0) -> subprocess.CompletedProcess:
    """Run a command in an isolated process group with a hard tree timeout."""
    kwargs = {}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    started = time.monotonic()
    process = subprocess.Popen(
        list(command), cwd=cwd, env=None if env is None else dict(env),
        stdout=stdout, stderr=subprocess.STDOUT, **kwargs,
    )
    if os.name == "nt":
        _create_windows_kill_job(process)
    try:
        return_code = process.wait(timeout=timeout_seconds)
    except subprocess.TimeoutExpired as exc:
        terminated = terminate_process_tree(process, grace_seconds=grace_seconds)
        elapsed = time.monotonic() - started
        if stdout not in (None, subprocess.DEVNULL, subprocess.PIPE, subprocess.STDOUT):
            try:
                stdout.flush()
            except (AttributeError, OSError):
                pass
        raise ProcessTreeTimeout(command, timeout_seconds, elapsed, terminated) from exc
    finally:
        # Closing a kill-on-close job also cleans up any child left running
        # after a command's root process exits normally.
        if os.name == "nt":
            _close_windows_job(process)
    result = subprocess.CompletedProcess(list(command), return_code)
    if check and return_code != 0:
        raise subprocess.CalledProcessError(return_code, list(command))
    return result
