"""Windows file operations shared by the application and copied Blender kits.

Use synchronous handles, release locks on close, and keep the locked byte well
past EOF so Windows mandatory byte locks cannot block a read of render_slot.py.
"""
from contextlib import contextmanager
import ctypes as C
from ctypes import wintypes as W
import errno
import msvcrt
import os
from pathlib import Path
import stat
import time

LOCK_SH, LOCK_EX, LOCK_NB = 1, 2, 4
_KERNEL = C.WinDLL("kernel32", use_last_error=True)


class _Overlapped(C.Structure):
    _fields_ = [("Internal", C.c_size_t), ("InternalHigh", C.c_size_t),
                ("Offset", W.DWORD), ("OffsetHigh", W.DWORD), ("hEvent", W.HANDLE)]


_lock = _KERNEL.LockFileEx
_lock.argtypes = (W.HANDLE, W.DWORD, W.DWORD, W.DWORD, W.DWORD, C.POINTER(_Overlapped))
_lock.restype = W.BOOL


def flock(file, mode):
    if mode & ~LOCK_NB not in (LOCK_EX, LOCK_SH):
        raise ValueError("Expected a shared or exclusive file lock")
    fd = file if isinstance(file, int) else file.fileno()
    handle = msvcrt.get_osfhandle(fd)
    flags = (2 if mode & LOCK_EX else 0) | (1 if mode & LOCK_NB else 0)
    if not _lock(handle, flags, 0, 1, 0, C.byref(_Overlapped(Offset=0x7fffff00))):
        error = C.get_last_error()
        if error == 33:  # ERROR_LOCK_VIOLATION
            raise BlockingIOError(errno.EAGAIN, "Resource already locked")
        raise C.WinError(error)


_create = _KERNEL.CreateFileW
_create.argtypes = (W.LPCWSTR, W.DWORD, W.DWORD, W.LPVOID, W.DWORD, W.DWORD, W.HANDLE)
_create.restype = W.HANDLE
_close = _KERNEL.CloseHandle
_close.argtypes = (W.HANDLE,)
_close.restype = W.BOOL
_query = _KERNEL.GetFileInformationByHandleEx
_query.argtypes = (W.HANDLE, C.c_int, W.LPVOID, W.DWORD)
_query.restype = W.BOOL


def _checked_handle(path, *, folder=False, create=False):
    # OPEN_REPARSE_POINT inspects the entry itself, including junctions.
    # Do not share deletion while a directory is used for relative operations.
    flags = 0x00200000 | (0x02000000 if folder else 0)
    handle = _create(os.fspath(path), 0x80 if folder else 0x80000000,
                     3, None, 4 if create else 3, flags, None)
    if handle == W.HANDLE(-1).value:
        raise C.WinError(C.get_last_error())
    try:
        info = (W.DWORD * 2)()
        if not _query(handle, 9, C.byref(info), C.sizeof(info)):  # FileAttributeTagInfo
            raise C.WinError(C.get_last_error())
        if (info[0] & stat.FILE_ATTRIBUTE_REPARSE_POINT or
                bool(info[0] & stat.FILE_ATTRIBUTE_DIRECTORY) != folder):
            raise ValueError(f"请使用实际的本地文件或目录，不能使用链接或重解析点 {path}")
        return handle
    except BaseException:
        _close(handle)
        raise


@contextmanager
def directory(path):
    path = Path(path).absolute()
    handle = _checked_handle(path, folder=True)
    try:
        yield path
    finally:
        _close(handle)


def open_read(path, *, create=False):
    handle = _checked_handle(path, create=create)
    try:
        # Transfer ownership to the descriptor. Never translate binary data.
        return msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except BaseException:
        _close(handle)
        raise


def publish_status(tmp, dest):
    # Readers can briefly hold a handle that denies replacement on Windows.
    for attempt in range(9):
        try:
            tmp.replace(dest)
            return
        except PermissionError:
            if attempt == 8:
                raise
            time.sleep(.025 * (attempt + 1))
