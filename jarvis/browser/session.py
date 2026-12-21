"""Keeping a sign-in that the browser itself will not keep (v0.29.0, Canvas).

Chrome throws a site's session cookies away when its last window closes. Measured in Jarvis's profile on Laptop A,
27 Nov: 644 cookies, 0 of them session cookies, so the USask sign-in never survived. USask does not let students make
Canvas access tokens, so the browser session is the only way in.

So Jarvis keeps the session himself: after he sees that the sign-in worked, he copies the cookies of the sign-in's
own sites out of his browser and puts them back every time that browser starts. On disk they are encrypted with
Windows' own per-user protection (DPAPI): only De Wet's Windows account on this laptop can read them. They are
never logged, never shown, never sent anywhere but to the sites they belong to. Not passwords: Jarvis never reads
what is typed (C26). T1.
"""
from __future__ import annotations

import ctypes
import json
import os
from pathlib import Path
from typing import Any

SITES = ("usask.ca", "instructure.com", "canvaslms.com")   # the sign-in's own sites; nothing else is ever kept
KEEP = ("name", "value", "domain", "path", "expires", "httpOnly", "secure", "sameSite")


def ours(cookie: dict, sites: tuple[str, ...] = SITES) -> bool:
    domain = str(cookie.get("domain") or "").lstrip(".").lower()
    return any(domain == s or domain.endswith("." + s) for s in sites)


def tidy(cookies: list[dict], sites: tuple[str, ...] = SITES) -> list[dict]:
    """Only the sign-in's sites, only the fields a browser takes back. A session cookie has no expiry: leave it out."""
    out = []
    for c in cookies or []:
        if not ours(c, sites) or not c.get("name"):
            continue
        row = {k: c[k] for k in KEEP if k in c and c[k] is not None}
        if float(row.get("expires", -1) or -1) <= 0:
            row.pop("expires", None)
        out.append(row)
    return out


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_ulong), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi(data: bytes, protect: bool) -> bytes | None:
    """Windows' per-user encryption. None anywhere else or when Windows refuses."""
    if os.name != "nt":
        return None
    try:
        crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
        buf = ctypes.create_string_buffer(data, len(data))
        src, dst = _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), _Blob()
        call = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
        if not call(ctypes.byref(src), None, None, None, None, 0, ctypes.byref(dst)):
            return None
        try:
            return ctypes.string_at(dst.pbData, dst.cbData)
        finally:
            kernel32.LocalFree(dst.pbData)
    except Exception:  # noqa: BLE001 - no DPAPI: the session simply isn't kept on disk
        return None


class KeptSession:
    """The cookies of one sign-in, in memory while the core runs and encrypted on disk between runs."""

    def __init__(self, path: Path, *, seal: Any = None, unseal: Any = None) -> None:
        self.path = Path(path)
        self._seal = seal or (lambda b: _dpapi(b, True))
        self._unseal = unseal or (lambda b: _dpapi(b, False))
        self._cookies: list[dict] | None = None

    def cookies(self) -> list[dict]:
        if self._cookies is None:
            self._cookies = []
            try:
                plain = self._unseal(self.path.read_bytes())
                rows = json.loads(plain.decode("utf-8")) if plain else []
                self._cookies = tidy(rows if isinstance(rows, list) else [])
            except (OSError, ValueError, AttributeError):
                self._cookies = []
        return list(self._cookies)

    def keep(self, cookies: list[dict]) -> int:
        """Remember these (filtered to the sign-in's sites). → how many were kept."""
        self._cookies = tidy(cookies)
        sealed = self._seal(json.dumps(self._cookies).encode("utf-8")) if self._cookies else None
        try:
            if sealed:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.path.with_suffix(".tmp")
                tmp.write_bytes(sealed)
                tmp.replace(self.path)
        except OSError:
            pass   # kept in memory for this run; he signs in again after a restart
        return len(self._cookies)

    def forget(self) -> None:
        self._cookies = []
        try:
            self.path.write_bytes(b"")   # emptied, never deleted behind his back
        except OSError:
            pass
