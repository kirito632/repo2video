"""Windows Job Object：把子进程树放进 KILL_ON_JOB_CLOSE 作业对象（移植自 DM-Code-Agent）。"""

from __future__ import annotations

import ctypes
import sys

if sys.platform == "win32":  # pragma: no branch
    from ctypes import wintypes

    _WinDLL = getattr(ctypes, "WinDLL", None)
    _kernel32 = _WinDLL("kernel32", use_last_error=True) if _WinDLL is not None else None

    _JobObjectExtendedLimitInformation = 9
    _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000

    class _BasicLimit(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _IoCounters(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_uint64),
            ("WriteOperationCount", ctypes.c_uint64),
            ("OtherOperationCount", ctypes.c_uint64),
            ("ReadTransferCount", ctypes.c_uint64),
            ("WriteTransferCount", ctypes.c_uint64),
            ("OtherTransferCount", ctypes.c_uint64),
        ]

    class _ExtendedLimit(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _BasicLimit),
            ("IoInfo", _IoCounters),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    if _kernel32 is not None:
        _kernel32.CreateJobObjectW.restype = wintypes.HANDLE
        _kernel32.CreateJobObjectW.argtypes = [wintypes.LPCVOID, wintypes.LPCWSTR]
        _kernel32.SetInformationJobObject.restype = wintypes.BOOL
        _kernel32.SetInformationJobObject.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            wintypes.LPVOID,
            wintypes.DWORD,
        ]
        _kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
        _kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        _kernel32.TerminateJobObject.restype = wintypes.BOOL
        _kernel32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
        _kernel32.CloseHandle.restype = wintypes.BOOL
        _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]


def attach(process_handle: int) -> int | None:
    """将已启动的子进程绑定到 KILL_ON_JOB_CLOSE 作业对象。"""
    if sys.platform != "win32" or _kernel32 is None:  # pragma: no cover
        return None
    job = _kernel32.CreateJobObjectW(None, None)
    if not job:
        return None

    info = _ExtendedLimit()
    info.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    configured = _kernel32.SetInformationJobObject(
        job,
        _JobObjectExtendedLimitInformation,
        ctypes.byref(info),
        ctypes.sizeof(info),
    )
    if not configured:
        _kernel32.CloseHandle(job)
        return None

    if not _kernel32.AssignProcessToJobObject(job, wintypes.HANDLE(process_handle)):
        _kernel32.CloseHandle(job)
        return None
    return int(job)


def terminate(job: int) -> bool:
    """终止作业对象内的整棵子进程树。"""
    if sys.platform != "win32" or _kernel32 is None:  # pragma: no cover
        return False
    return bool(_kernel32.TerminateJobObject(wintypes.HANDLE(job), 1))


def close(job: int) -> None:
    """关闭作业句柄，触发内核清理残留后台进程。"""
    if sys.platform != "win32" or _kernel32 is None:  # pragma: no cover
        return
    _kernel32.CloseHandle(wintypes.HANDLE(job))
