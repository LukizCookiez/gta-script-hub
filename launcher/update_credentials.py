from __future__ import annotations

import ctypes
import os
import tempfile
from ctypes import wintypes
from pathlib import Path


class CredentialError(ValueError):
    pass


def validate_token(token: str) -> str:
    if (not isinstance(token, str) or not 1 <= len(token) <= 4096
            or any(ord(character) < 33 or ord(character) > 126 for character in token)):
        raise CredentialError("Enter a valid GitHub token without spaces or line breaks.")
    return token


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


def _dpapi(data: bytes, *, decrypt: bool) -> bytes:
    if os.name != "nt":
        raise CredentialError("Encrypted update credentials require Windows.")
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    source_buffer = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    source = _Blob(len(data), source_buffer)
    result = _Blob()
    if decrypt:
        operation = crypt32.CryptUnprotectData
        operation.argtypes = [ctypes.POINTER(_Blob), ctypes.c_void_p, ctypes.c_void_p,
                              ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD,
                              ctypes.POINTER(_Blob)]
        arguments = (ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result))
    else:
        operation = crypt32.CryptProtectData
        operation.argtypes = [ctypes.POINTER(_Blob), wintypes.LPCWSTR, ctypes.c_void_p,
                              ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD,
                              ctypes.POINTER(_Blob)]
        arguments = (ctypes.byref(source), "GTA Script Hub updates", None, None,
                     None, 1, ctypes.byref(result))
    operation.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    try:
        if not operation(*arguments):
            raise CredentialError("Windows could not unlock the update credential.")
        return ctypes.string_at(result.pbData, result.cbData)
    finally:
        ctypes.memset(source_buffer, 0, len(data))
        if result.pbData:
            ctypes.memset(result.pbData, 0, result.cbData)
            kernel32.LocalFree(result.pbData)


class UpdateCredentialStore:
    """DPAPI current-user storage; reconnect GitHub on each computer."""

    def __init__(self, root: Path, *, protect=None, unprotect=None):
        self.path = Path(root) / "update-credential.bin"
        self._protect = protect or (lambda data: _dpapi(data, decrypt=False))
        self._unprotect = unprotect or (lambda data: _dpapi(data, decrypt=True))

    def load(self) -> str | None:
        try:
            if self.path.is_symlink():
                raise CredentialError("Reconnect GitHub to replace the saved credential.")
            try:
                with self.path.open("rb") as stream:
                    data = stream.read(65537)
            except FileNotFoundError:
                return None
            if not data or len(data) > 65536:
                raise CredentialError("Reconnect GitHub to replace the saved credential.")
            return validate_token(self._unprotect(data).decode("ascii"))
        except Exception:
            raise CredentialError("Reconnect GitHub to replace the saved credential.") from None

    def save(self, token: str) -> None:
        validate_token(token)
        temporary = None
        try:
            encrypted = self._protect(token.encode("ascii"))
            if not isinstance(encrypted, bytes) or not encrypted or len(encrypted) > 65536:
                raise CredentialError("Windows could not save the update credential.")
            self.path.parent.mkdir(parents=True, exist_ok=True)
            descriptor, temporary = tempfile.mkstemp(prefix=".update-credential-", dir=self.path.parent)
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(encrypted)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
        except Exception:
            raise CredentialError("Windows could not save the encrypted update credential.") from None
        finally:
            if temporary is not None:
                Path(temporary).unlink(missing_ok=True)

    def forget(self) -> None:
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            raise CredentialError("Windows could not remove the saved update credential.") from None
