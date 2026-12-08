"""Password protection for the saved camera list.

On Windows, passwords are encrypted with DPAPI, which ties them to the current
Windows user account. Elsewhere they are stored as plain text.
"""
import base64
import ctypes
import sys

if sys.platform == "win32":
    from ctypes import wintypes

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    _crypt32 = ctypes.windll.crypt32
    _kernel32 = ctypes.windll.kernel32
    _kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    _CRYPTPROTECT_UI_FORBIDDEN = 0x1

    def _call(func, data: bytes) -> bytes | None:
        buf = ctypes.create_string_buffer(data, len(data))
        blob_in = _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
        blob_out = _Blob()
        if not func(ctypes.byref(blob_in), None, None, None, None,
                    _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(blob_out)):
            return None
        try:
            return ctypes.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            _kernel32.LocalFree(ctypes.cast(blob_out.pbData, ctypes.c_void_p))


def protect(secret: str) -> str:
    if not secret:
        return ""
    if sys.platform == "win32":
        out = _call(_crypt32.CryptProtectData, secret.encode("utf-8"))
        if out is not None:
            return "dpapi:" + base64.b64encode(out).decode("ascii")
    return "plain:" + secret


def unprotect(value: str) -> str:
    if not value:
        return ""
    if value.startswith("plain:"):
        return value[6:]
    if value.startswith("dpapi:"):
        if sys.platform != "win32":
            return ""
        try:
            raw = base64.b64decode(value[6:])
        except ValueError:
            return ""
        out = _call(_crypt32.CryptUnprotectData, raw)
        return out.decode("utf-8") if out is not None else ""
    return value
