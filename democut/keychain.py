"""A key the user trusts DemoCut with, kept by the system's own store.

The Keychain on a Mac (``security``), the Credential Manager on Windows, the
Secret Service on Linux (``secret-tool``). The key travels on standard input or in
memory: never in a command line, where any program can read it, and never in a file
of DemoCut's.
"""

from __future__ import annotations

import ctypes
import re
import shutil
import subprocess
from typing import Any, List, Optional

from democut import platform_support as plat

ACCOUNT = "democut"
# What a key is made of. Nothing here can end a quoted word of `security -i`.
SHAPE = re.compile(r"^[A-Za-z0-9_\-.:/+=~|]{8,2000}$")
TIMEOUT = 30


class NoStore(RuntimeError):
    """This computer has nowhere safe to keep a key, or would not."""


def _tool(command: List[str], given: str = "") -> Optional[str]:
    """What a system tool answers, None when it refuses. Its own words may hold the key."""
    try:
        done = subprocess.run(command, input=given.encode("utf-8"), stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.decode("utf-8", "replace") if done.returncode == 0 else None


def name() -> str:
    """What the user calls the place."""
    return {"darwin": "macOS Keychain", "windows": "Windows Credential Manager"}.get(
        plat.current_os(), "Secret Service")


def possible() -> bool:
    return plat.current_os() in ("darwin", "windows") or bool(shutil.which("secret-tool"))


def read(item: str) -> Optional[str]:
    system = plat.current_os()
    if system == "darwin":
        found = _tool(["security", "find-generic-password", "-s", item, "-a", ACCOUNT, "-w"])
    elif system == "windows":
        found = _Windows().read(item)
    else:
        found = _tool(["secret-tool", "lookup", "service", item, "account", ACCOUNT])
    return (found or "").strip() or None


def keep(item: str, key: str) -> None:
    if not SHAPE.match(key):
        raise ValueError("this does not look like a key")
    system = plat.current_os()
    if system == "darwin":
        # `security` reads its commands on standard input. It says 0 whatever happens there.
        _tool(["security", "-i"], 'add-generic-password -U -s "%s" -a "%s" -w "%s"\n'
              % (item, ACCOUNT, key))
    elif system == "windows":
        _Windows().keep(item, key)
    else:
        _tool(["secret-tool", "store", "--label", item, "service", item, "account", ACCOUNT], key)
    if read(item) != key:
        raise NoStore("the key could not be kept in the %s" % name())


def forget(item: str) -> None:
    system = plat.current_os()
    if system == "darwin":
        _tool(["security", "delete-generic-password", "-s", item, "-a", ACCOUNT])
    elif system == "windows":
        _Windows().forget(item)
    else:
        _tool(["secret-tool", "clear", "service", item, "account", ACCOUNT])
    if read(item):
        raise NoStore("the key could not be removed from the %s" % name())


class _Credential(ctypes.Structure):
    """CREDENTIALW, with its FILETIME as the two numbers it is."""
    _fields_ = [("Flags", ctypes.c_uint32), ("Type", ctypes.c_uint32),
                ("TargetName", ctypes.c_wchar_p), ("Comment", ctypes.c_wchar_p),
                ("LastWritten", ctypes.c_uint32 * 2), ("CredentialBlobSize", ctypes.c_uint32),
                ("CredentialBlob", ctypes.c_void_p), ("Persist", ctypes.c_uint32),
                ("AttributeCount", ctypes.c_uint32), ("Attributes", ctypes.c_void_p),
                ("TargetAlias", ctypes.c_wchar_p), ("UserName", ctypes.c_wchar_p)]


GENERIC, LOCAL_MACHINE = 1, 2


def _advapi() -> Any:
    library = ctypes.WinDLL("advapi32", use_last_error=True)
    library.CredReadW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32,
                                  ctypes.POINTER(ctypes.POINTER(_Credential))]
    library.CredWriteW.argtypes = [ctypes.POINTER(_Credential), ctypes.c_uint32]
    library.CredDeleteW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32]
    library.CredFree.argtypes = [ctypes.c_void_p]
    library.CredFree.restype = None
    return library


class _Windows(object):
    def __init__(self) -> None:
        self.library = _advapi()

    def read(self, item: str) -> Optional[str]:
        found = ctypes.POINTER(_Credential)()
        if not self.library.CredReadW(item, GENERIC, 0, ctypes.byref(found)):
            return None
        try:
            kept = found.contents
            return ctypes.string_at(kept.CredentialBlob, kept.CredentialBlobSize).decode(
                "utf-8", "replace")
        finally:
            self.library.CredFree(found)

    def keep(self, item: str, key: str) -> None:
        blob = ctypes.create_string_buffer(key.encode("utf-8"))
        self.library.CredWriteW(ctypes.byref(_Credential(
            Type=GENERIC, TargetName=item, CredentialBlobSize=len(blob) - 1,
            CredentialBlob=ctypes.cast(blob, ctypes.c_void_p), Persist=LOCAL_MACHINE,
            UserName=ACCOUNT)), 0)

    def forget(self, item: str) -> None:
        self.library.CredDeleteW(item, GENERIC, 0)
