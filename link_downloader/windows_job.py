"""Keep the worker and any FFmpeg or Deno children in one Windows job.

Also provides focused Windows desktop hardening helpers:
- :func:`background_flags`: lower priority for heavy background tools
  (``ffmpeg``, ``ffprobe``, ``pan-engine``) so merges/checks don't stutter UI;
- :func:`stay_awake`: keep the system awake only while active transfers run;
- :func:`free_children`: strip frozen DLL/Qt plugin inheritance before opening
  external players or browsers so future updates aren't blocked by WinError 5.
"""

import ctypes
import os
import sys
from ctypes import wintypes


class BasicLimitInformation(ctypes.Structure):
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


class ExtendedLimitInformation(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", BasicLimitInformation),
        ("IoInfo", ctypes.c_uint64 * 6),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
kernel32.CreateJobObjectW.restype = wintypes.HANDLE
kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
kernel32.SetInformationJobObject.restype = wintypes.BOOL
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL

PROCESS_TERMINATE = 0x0001
PROCESS_SET_QUOTA = 0x0100
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9


def attach_process(pid):
    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())

    try:
        limits = ExtendedLimitInformation()
        limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not kernel32.SetInformationJobObject(
            job, JOB_OBJECT_EXTENDED_LIMIT_INFORMATION, ctypes.byref(limits), ctypes.sizeof(limits)
        ):
            raise ctypes.WinError(ctypes.get_last_error())

        process = kernel32.OpenProcess(PROCESS_SET_QUOTA | PROCESS_TERMINATE, False, pid)
        if not process:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            if not kernel32.AssignProcessToJobObject(job, process):
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            kernel32.CloseHandle(process)
    except OSError:
        kernel32.CloseHandle(job)
        raise
    return job


def close_job(job):
    kernel32.CloseHandle(job)


BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
_PRIORITY_FLAGS = 0x00000040 | 0x00000020 | 0x00000080 | 0x00000100 | 0x00004000 | 0x00008000
_BACKGROUND_EXES = frozenset({"ffmpeg", "ffprobe", "pan-engine"})
ES_SYSTEM_REQUIRED = 0x00000001
ES_CONTINUOUS = 0x80000000


def _program_name(args):
    first = (args[0] if args else "") if isinstance(args, (list, tuple)) else args
    if isinstance(first, bytes):
        first = first.decode("utf-8", "ignore")
    if not isinstance(first, (str, os.PathLike)):
        return ""
    raw = os.fspath(first)
    if isinstance(args, str):
        raw = raw[1:].split('"', 1)[0] if raw.startswith('"') else raw.split(" ", 1)[0]
    name = os.path.basename(raw).lower()
    return name[:-4] if name.endswith(".exe") else name


def background_flags(args, creationflags=0):
    """Add ``BELOW_NORMAL_PRIORITY_CLASS`` for heavy background engines."""
    flags = int(creationflags or 0)
    if _program_name(args) in _BACKGROUND_EXES and not (flags & _PRIORITY_FLAGS):
        return flags | BELOW_NORMAL_PRIORITY_CLASS
    return flags


def stay_awake(active=True):
    """Prevent idle system sleep during active downloads; safe no-op off Windows."""
    if os.name != "nt":
        return False
    state = ES_SYSTEM_REQUIRED if active else ES_CONTINUOUS
    try:
        return bool(kernel32.SetThreadExecutionState(state))
    except (AttributeError, OSError):
        return False


def free_children():
    """Stop external apps launched from a frozen build from inheriting our DLL/Qt paths."""
    base = getattr(sys, "_MEIPASS", None)
    if sys.platform != "win32" or not base:
        return False
    try:
        if hasattr(os, "add_dll_directory"):
            os.add_dll_directory(base)
        kernel32.SetDllDirectoryW(None)
    except (AttributeError, OSError):
        return False
    for key in ("QT_PLUGIN_PATH", "QML2_IMPORT_PATH"):
        os.environ.pop(key, None)
    norm_base = os.path.normcase(base)
    os.environ["PATH"] = os.pathsep.join(
        part
        for part in os.environ.get("PATH", "").split(os.pathsep)
        if os.path.normcase(part) != norm_base
    )
    return True
