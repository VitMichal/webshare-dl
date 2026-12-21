"""Minimal async client for the Webshare.cz XML API (free tier)."""
from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET
from typing import Optional

import httpx

API_BASE = "https://webshare.cz/api/"
USER_AGENT = "webshare-dl/1.0"

IDENT_RE = re.compile(r"https?://(?:www\.)?(?:en\.)?webshare\.cz/(?:#/)?file/(\w+)", re.I)


def parse_ident(url: str) -> Optional[str]:
    m = IDENT_RE.search(url.strip())
    return m.group(1) if m else None


class WebshareError(Exception):
    """kind: 'permanent' | 'temporary' | 'slot_busy' | 'auth'"""

    def __init__(self, code: str, message: str, kind: str):
        super().__init__(f"{message or code} ({code})" if code else message)
        self.code = code
        self.message = message or code
        self.kind = kind


_PERMANENT_CODES = {
    "FILE_INFO_FATAL_1": "File not found",
    "FILE_INFO_FATAL_2": "Wrong password",
    "FILE_INFO_FATAL_3": "File is not public or is blocked (copyright)",
    "FILE_LINK_FATAL_1": "File not found",
    "FILE_LINK_FATAL_3": "Wrong password",
    "FILE_LINK_FATAL_6": "File is not public or is blocked (copyright)",
}


def _classify(code: str) -> str:
    if code == "FILE_LINK_FATAL_5":
        return "slot_busy"
    if code in _PERMANENT_CODES:
        return "permanent"
    if code.startswith("LOGIN_") or code.startswith("SALT_"):
        return "auth"
    return "temporary"


# --- md5-crypt ($1$) in pure Python (the stdlib `crypt` module is gone in 3.13) ---
_ITOA64 = "./0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"


def md5_crypt(password: str, salt: str) -> str:
    pw = password.encode("utf-8")
    magic = b"$1$"
    if salt.startswith("$1$"):
        salt = salt[3:]
    salt_b = salt.split("$", 1)[0][:8].encode("utf-8")

    ctx = hashlib.md5(pw + magic + salt_b)
    alt = hashlib.md5(pw + salt_b + pw).digest()
    n = len(pw)
    while n > 0:
        ctx.update(alt[: min(16, n)])
        n -= 16
    i = len(pw)
    while i:
        ctx.update(b"\x00" if i & 1 else pw[:1])
        i >>= 1
    final = ctx.digest()

    for i in range(1000):
        c = hashlib.md5()
        c.update(pw if i & 1 else final)
        if i % 3:
            c.update(salt_b)
        if i % 7:
            c.update(pw)
        c.update(final if i & 1 else pw)
        final = c.digest()

    def to64(v: int, n: int) -> str:
        out = ""
        while n > 0:
            out += _ITOA64[v & 0x3F]
            v >>= 6
            n -= 1
        return out

    f = final
    enc = (
        to64((f[0] << 16) | (f[6] << 8) | f[12], 4)
        + to64((f[1] << 16) | (f[7] << 8) | f[13], 4)
        + to64((f[2] << 16) | (f[8] << 8) | f[14], 4)
        + to64((f[3] << 16) | (f[9] << 8) | f[15], 4)
        + to64((f[4] << 16) | (f[10] << 8) | f[5], 4)
        + to64(f[11], 2)
    )
    return "$1$" + salt_b.decode("utf-8") + "$" + enc


def hash_password(password: str, salt: str) -> str:
    """Webshare scheme: SHA1(MD5_CRYPT(password, salt)) as hex."""
    return hashlib.sha1(md5_crypt(password, salt).encode("utf-8")).hexdigest()


class Webshare:
    def __init__(self) -> None:
        self.client = httpx.AsyncClient(
            timeout=httpx.Timeout(30.0, read=120.0),
            headers={"User-Agent": USER_AGENT, "Accept": "text/xml; charset=UTF-8"},
        )

    async def close(self) -> None:
        await self.client.aclose()

    async def _call(self, method: str, **data: str) -> ET.Element:
        r = await self.client.post(API_BASE + method + "/", data=data)
        r.raise_for_status()
        try:
            root = ET.fromstring(r.text)
        except ET.ParseError as e:
            raise WebshareError("", f"Unexpected API response ({e})", "temporary")
        if (root.findtext("status") or "") != "OK":
            code = root.findtext("code") or ""
            msg = _PERMANENT_CODES.get(code) or root.findtext("message") or "API error"
            raise WebshareError(code, msg, _classify(code))
        return root

    async def login(self, username: str, password: str) -> str:
        root = await self._call("salt", username_or_email=username)
        salt = root.findtext("salt")
        if not salt:
            raise WebshareError("SALT", "User not found", "auth")
        root = await self._call(
            "login",
            username_or_email=username,
            password=hash_password(password, salt),
            keep_logged_in="1",
        )
        token = root.findtext("token")
        if not token:
            raise WebshareError("LOGIN", "Login failed", "auth")
        return token

    async def file_info(self, ident: str, pw_hash: str = "", wst: str = "") -> dict:
        root = await self._call("file_info", ident=ident, password=pw_hash, wst=wst)

        def txt(tag: str) -> str:
            return (root.findtext(tag) or "").strip()

        size = txt("size")
        return {
            "name": txt("name"),
            "size": int(size) if size.isdigit() else None,
            "password": txt("password") == "1",
            "removed": txt("removed") == "1",
        }

    async def file_password_salt(self, ident: str) -> str:
        root = await self._call("file_password_salt", ident=ident)
        return root.findtext("salt") or ""

    async def verify_file_password(self, ident: str, pw_hash: str) -> bool:
        root = await self._call("verify_file_password", ident=ident, password=pw_hash)
        return (root.findtext("correct") or "") == "1"

    async def file_link(self, ident: str, pw_hash: str = "", wst: str = "") -> str:
        root = await self._call(
            "file_link",
            ident=ident,
            password=pw_hash,
            download_type="file_download",
            force_https="1",
            wst=wst,
        )
        link = root.findtext("link")
        if not link:
            raise WebshareError("", "API returned no download link", "temporary")
        return link
