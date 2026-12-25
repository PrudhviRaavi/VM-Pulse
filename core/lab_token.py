"""Keep a receiver token across launcher sessions only after explicit pairing."""
import ctypes
import os
from pathlib import Path
import secrets
import tempfile


def _dpapi(data, protect):
    """Use the current Windows user's DPAPI key. No shell or temporary plaintext."""
    class Blob(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]

    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    transform = crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    transform.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                          ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(Blob)]
    buf = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.addressof(buf))
    result = Blob()
    # CRYPTPROTECT_UI_FORBIDDEN, no machine-wide key or optional entropy.
    if not transform(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        kernel.LocalFree(result.data)


def token_path():
    if os.name == "nt":
        return Path(os.environ["LOCALAPPDATA"]) / "VM-Pulse" / "receiver.dpapi"
    return Path.home() / ".config" / "vm-pulse" / "receiver.token"


def receiver_token(pair=False):
    """Return (token, show_for_manual_entry). Never silently rotate a saved token."""
    override = os.getenv("VM_PULSE_TOKEN")
    if override:
        if pair:
            raise ValueError("Unset VM_PULSE_TOKEN before pairing. It overrides the saved token.")
        return override, False
    path = token_path()
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        token = secrets.token_hex(16)
        if pair:
            data = token.encode("ascii")
            if os.name == "nt":
                data = _dpapi(data, True)
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
                tmp.write(data)
            try:
                os.replace(tmp.name, path)
            finally:
                Path(tmp.name).unlink(missing_ok=True)
        return token, True
    if os.name == "nt":
        data = _dpapi(data, False)
    if len(data) != 32 or any(c not in b"0123456789abcdef" for c in data):
        raise ValueError(f"Invalid receiver key at {path}. Move it aside and pair again.")
    return data.decode("ascii"), pair
