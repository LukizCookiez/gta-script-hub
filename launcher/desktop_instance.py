from __future__ import annotations

import ctypes
import os
from ctypes import wintypes


class DesktopInstance:
    def __init__(self) -> None:
        self.handle = None

    def acquire(self) -> bool:
        if os.name != "nt":
            return True
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenMutexW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
        kernel.OpenMutexW.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        for name in ("Local\\GtaScriptHub.Update", "Local\\GtaScriptHub.Setup"):
            gate = kernel.OpenMutexW(0x00100000, False, name)
            if gate:
                kernel.CloseHandle(gate)
                return False
        kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        kernel.CreateMutexW.restype = wintypes.HANDLE
        self.handle = kernel.CreateMutexW(None, False, "Local\\GtaScriptHub.Desktop")
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        if ctypes.get_last_error() == 183:
            return False
        for name in ("Local\\GtaScriptHub.Update", "Local\\GtaScriptHub.Setup"):
            gate = kernel.OpenMutexW(0x00100000, False, name)
            if gate:
                kernel.CloseHandle(gate)
                self.close()
                return False
        return True

    def close(self) -> None:
        if self.handle:
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.CloseHandle.argtypes = [wintypes.HANDLE]
            kernel.CloseHandle(self.handle)
            self.handle = None
