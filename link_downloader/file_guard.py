"""Ownership checks for local products. Never unlink a path after closing its verifier."""
import hashlib
import os
import stat
from contextlib import contextmanager
from pathlib import Path


def file_identity(st: os.stat_result) -> str:
    if not stat.S_ISREG(st.st_mode) or not st.st_ino or st.st_nlink != 1:
        return ""
    if getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        return ""
    return f"{st.st_dev}:{st.st_ino}:{st.st_mtime_ns}"


def remove_verified(path: Path, identity: str, size: int, digest: str) -> bool:
    """Use the same write-denying Windows handle to verify and mark for deletion."""
    if not identity or not digest or type(size) is not int or not path.is_absolute():
        return False
    try:
        if path.resolve(strict=True) != path or file_identity(path.lstat()) != identity:
            return False
        if os.name != "nt":
            return False  # No path-based fallback with a check/unlink race.
        return _remove_windows(path, identity, size, digest)
    except (OSError, ValueError, RuntimeError):
        return False


@contextmanager
def locked_read(path: Path, *, allow_delete=False):
    """Hold a read handle that blocks concurrent writes and renames on Windows."""
    if os.name != "nt":
        with path.open("rb") as stream:
            yield stream
        return
    import ctypes as ct
    from ctypes import wintypes as wt
    import msvcrt

    kernel = ct.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, wt.LPVOID, wt.DWORD, wt.DWORD, wt.HANDLE]
    create.restype = wt.HANDLE
    # GENERIC_READ, optional DELETE, FILE_SHARE_READ, OPEN_EXISTING, OPEN_REPARSE_POINT
    handle = create(str(path), 0x80010000 if allow_delete else 0x80000000, 1, None, 3, 0x00200000, None)
    if handle == wt.HANDLE(-1).value:
        raise ct.WinError(ct.get_last_error())
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except BaseException:
        kernel.CloseHandle(wt.HANDLE(handle))
        raise
    with os.fdopen(fd, "rb") as stream:
        yield stream


def _remove_windows(path, identity, size, digest):
    import ctypes as ct
    from ctypes import wintypes as wt
    import msvcrt

    dispose = ct.WinDLL("kernel32", use_last_error=True).SetFileInformationByHandle
    dispose.argtypes = [wt.HANDLE, ct.c_int, wt.LPVOID, wt.DWORD]
    dispose.restype = wt.BOOL
    with locked_read(path, allow_delete=True) as stream:
        fd = stream.fileno()
        handle = msvcrt.get_osfhandle(fd)
        st = os.fstat(fd)
        if file_identity(st) != identity or st.st_size != size:
            return False
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            return False
        if file_identity(os.fstat(fd)) != identity:
            return False
        delete = ct.c_ubyte(1)
        return bool(dispose(handle, 4, ct.byref(delete), ct.sizeof(delete)))  # FileDispositionInfo
