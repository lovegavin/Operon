"""Nonblocking Windows named mutex shared by short filesystem operations."""

from contextlib import contextmanager


@contextmanager
def try_mutex(name):
    import ctypes
    from ctypes import wintypes
    api = ctypes.WinDLL('kernel32', use_last_error=True)
    api.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
    api.CreateMutexW.restype = wintypes.HANDLE
    api.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    api.WaitForSingleObject.restype = wintypes.DWORD
    api.ReleaseMutex.argtypes = (wintypes.HANDLE,)
    api.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = api.CreateMutexW(None, False, name)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    acquired = False
    try:
        status = api.WaitForSingleObject(handle, 0)
        acquired = status in (0, 0x80)  # acquired or abandoned
        if status == 0xFFFFFFFF:
            raise ctypes.WinError(ctypes.get_last_error())
        yield acquired
    finally:
        if acquired:
            api.ReleaseMutex(handle)
        api.CloseHandle(handle)
