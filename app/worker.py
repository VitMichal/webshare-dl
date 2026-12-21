"""The download queue: one download at a time, retries with backoff, slot waiting."""
from __future__ import annotations

import asyncio
import logging
import os
import time
from pathlib import Path
from typing import Optional

import httpx

from . import db as D
from .webshare import Webshare, WebshareError, hash_password

log = logging.getLogger("webshare-dl")

BACKOFF = [30, 60, 120, 300, 600, 900]  # seconds; last value is the cap
SLOT_RECHECK = 60  # seconds between checks while Webshare says the slot is busy
COOLDOWN = 45  # seconds between queue items (Webshare frees the slot slowly)
CHUNK = 256 * 1024


class Cancelled(Exception):
    pass


class DownloadError(Exception):
    pass


def safe_folder(root: Path, folder: str) -> Path:
    """Resolve a user-given subfolder under root; refuse anything that escapes it."""
    rel = (folder or "").replace("\\", "/").strip().strip("/")
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise ValueError("Folder may not contain '..'")
    target = root.joinpath(*parts) if parts else root
    target_res = target.resolve()
    if target_res != root.resolve() and root.resolve() not in target_res.parents:
        raise ValueError("Folder must be inside the downloads root")
    return target


def clean_folder(folder: str) -> str:
    rel = (folder or "").replace("\\", "/").strip().strip("/")
    return "/".join(p for p in rel.split("/") if p not in ("", "."))


def safe_filename(name: str, fallback: str) -> str:
    name = (name or "").replace("/", "_").replace("\\", "_").replace("\x00", "").strip()
    if name in ("", ".", ".."):
        name = fallback
    return name[:240]


def unique_path(folder: Path, name: str) -> Path:
    p = folder / name
    if not p.exists() and not Path(str(p) + ".part").exists():
        return p
    stem, suffix = os.path.splitext(name)
    i = 1
    while True:
        p = folder / f"{stem} ({i}){suffix}"
        if not p.exists() and not Path(str(p) + ".part").exists():
            return p
        i += 1


class Worker:
    def __init__(self, db: D.DB, ws: Webshare, root: Path) -> None:
        self.db = db
        self.ws = ws
        self.root = root
        self.progress: dict[int, dict] = {}
        self.cancelled: set[int] = set()
        self.wake = asyncio.Event()
        self.next_start_after = 0.0
        self._token: Optional[str] = None
        self._token_for: Optional[str] = None

    # ---------- helpers ----------
    def poke(self) -> None:
        self.wake.set()

    def cancel(self, item_id: int) -> None:
        self.cancelled.add(item_id)
        self.poke()

    def is_cancelled(self, item_id: int) -> bool:
        return item_id in self.cancelled or self.db.get(item_id) is None

    async def _sleep(self, seconds: float) -> None:
        try:
            await asyncio.wait_for(self.wake.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            pass
        self.wake.clear()

    async def _wait(self, item_id: int, seconds: float) -> bool:
        """Sleep up to `seconds`; return False if the item was cancelled meanwhile."""
        end = time.time() + seconds
        while time.time() < end:
            if self.is_cancelled(item_id):
                return False
            await self._sleep(min(2.0, end - time.time()))
        return not self.is_cancelled(item_id)

    def forget_token(self) -> None:
        self._token = None
        self._token_for = None

    async def wst(self) -> str:
        """Login token if credentials are configured, else '' (anonymous)."""
        user = self.db.get_setting("ws_username")
        pw = self.db.get_setting("ws_password")
        if not user or not pw:
            return ""
        key = f"{user}\n{pw}"
        if self._token and self._token_for == key:
            return self._token
        try:
            self._token = await self.ws.login(user, pw)
            self._token_for = key
            return self._token
        except Exception as e:  # fall back to anonymous rather than block the queue
            log.warning("Webshare login failed, continuing anonymously: %s", e)
            return ""

    # ---------- startup ----------
    def recover(self) -> list[int]:
        """Reset items interrupted by a restart. Returns ids that still need validation."""
        for item in self.db.items_with_status(*D.ACTIVE):
            if item["final_path"]:
                part = Path(item["final_path"] + ".part")
                if part.exists():
                    part.unlink()
            self.db.update(item["id"], status=D.QUEUED, error="Restarted after interruption", final_path=None)
        return [i["id"] for i in self.db.items_with_status(D.VALIDATING)]

    # ---------- validation ----------
    async def validate(self, item_id: int, password: Optional[str]) -> None:
        item = self.db.get(item_id)
        if not item:
            return
        self.db.update(item_id, status=D.VALIDATING, error=None)
        try:
            wst = await self.wst()
            info = await self.ws.file_info(item["ident"], "", wst)
            fields = {"name": info["name"] or item["ident"], "size": info["size"]}
            if info["removed"]:
                self.db.update(item_id, status=D.FAILED, error="File was removed from Webshare",
                               finished_at=time.time(), **fields)
                return
            pw_hash = None
            if info["password"]:
                if not password:
                    self.db.update(item_id, status=D.NEEDS_PASSWORD, error="File is password-protected", **fields)
                    return
                salt = await self.ws.file_password_salt(item["ident"])
                pw_hash = hash_password(password, salt)
                if not await self.ws.verify_file_password(item["ident"], pw_hash):
                    self.db.update(item_id, status=D.NEEDS_PASSWORD, error="Wrong password, try again", **fields)
                    return
            self.db.update(item_id, status=D.QUEUED, error=None, pw_hash=pw_hash, **fields)
            self.poke()
        except WebshareError as e:
            reason = e.message if e.kind == "permanent" else f"Could not check link: {e} (press Retry)"
            self.db.update(item_id, status=D.FAILED, error=reason, finished_at=time.time())
        except Exception as e:
            self.db.update(item_id, status=D.FAILED, error=f"Could not check link: {e or type(e).__name__} (press Retry)",
                           finished_at=time.time())

    # ---------- main loop ----------
    async def run(self) -> None:
        while True:
            try:
                if self.db.get_setting("paused") == "1":
                    await self._sleep(2)
                    continue
                wait = self.next_start_after - time.time()
                if wait > 0:
                    await self._sleep(min(wait, 2))
                    continue
                item = self.db.next_queued()
                if not item:
                    await self._sleep(2)
                    continue
                await self.process(item["id"])
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("Worker loop error")
                await asyncio.sleep(5)

    async def process(self, item_id: int) -> None:
        touched_webshare = False
        self.cancelled.discard(item_id)
        try:
            while True:
                item = self.db.get(item_id)
                if not item or self.is_cancelled(item_id):
                    return
                err: str
                try:
                    self.db.update(item_id, status=D.DOWNLOADING, error=None)
                    self.progress[item_id] = {"downloaded": 0, "speed": 0, "total": item["size"]}
                    wst = await self.wst()
                    link = await self.ws.file_link(item["ident"], item["pw_hash"] or "", wst)
                    touched_webshare = True
                    await self._download(item, link)
                    return
                except Cancelled:
                    return
                except WebshareError as e:
                    if e.kind == "slot_busy":
                        self.db.update(item_id, status=D.WAITING_SLOT,
                                       error="Webshare reports another download running from this IP")
                        self.progress[item_id] = {"next_check_at": time.time() + SLOT_RECHECK}
                        if not await self._wait(item_id, SLOT_RECHECK):
                            return
                        continue
                    if e.kind == "permanent":
                        self.db.update(item_id, status=D.FAILED, error=e.message, finished_at=time.time())
                        return
                    if wst:
                        self.forget_token()
                    err = str(e)
                except (httpx.HTTPError, OSError, DownloadError) as e:
                    err = str(e) or type(e).__name__

                attempts = (self.db.get(item_id) or item)["attempts"] + 1
                max_retries = max(1, int(self.db.get_setting("max_retries") or 10))
                if attempts >= max_retries:
                    self.db.update(item_id, attempts=attempts, status=D.FAILED,
                                   error=f"Gave up after {attempts} attempts: {err}", finished_at=time.time())
                    return
                delay = BACKOFF[min(attempts - 1, len(BACKOFF) - 1)]
                log.info("Item %s failed (%s), retry %s/%s in %ss", item_id, err, attempts, max_retries, delay)
                self.db.update(item_id, attempts=attempts, status=D.RETRY_WAIT,
                               error=f"{err} (attempt {attempts}/{max_retries})")
                self.progress[item_id] = {"next_retry_at": time.time() + delay}
                if not await self._wait(item_id, delay):
                    return
        finally:
            self.progress.pop(item_id, None)
            self.cancelled.discard(item_id)
            if touched_webshare:
                self.next_start_after = time.time() + COOLDOWN

    async def _download(self, item: dict, link: str) -> None:
        item_id = item["id"]
        folder = safe_folder(self.root, item["folder"])
        folder.mkdir(parents=True, exist_ok=True)
        name = safe_filename(item["name"] or "", item["ident"])
        final = unique_path(folder, name)
        part = Path(str(final) + ".part")
        self.db.update(item_id, final_path=str(final))
        try:
            async with self.ws.client.stream("GET", link, follow_redirects=False) as r:
                if r.status_code != 200:
                    loc = r.headers.get("location", "")
                    hint = " (redirected to an error page)" if "error" in loc else ""
                    raise DownloadError(f"Download server returned HTTP {r.status_code}{hint}")
                if "text/html" in r.headers.get("content-type", ""):
                    raise DownloadError("Download server returned a web page instead of the file")
                cl = r.headers.get("content-length")
                total = int(cl) if cl and cl.isdigit() else item["size"]
                prog = {"downloaded": 0, "speed": 0.0, "total": total}
                self.progress[item_id] = prog
                win_start, win_bytes = time.time(), 0
                with open(part, "wb") as f:
                    async for chunk in r.aiter_bytes(CHUNK):
                        if self.is_cancelled(item_id):
                            raise Cancelled()
                        f.write(chunk)
                        prog["downloaded"] += len(chunk)
                        win_bytes += len(chunk)
                        now = time.time()
                        if now - win_start >= 2:
                            inst = win_bytes / (now - win_start)
                            prog["speed"] = inst if not prog["speed"] else 0.7 * prog["speed"] + 0.3 * inst
                            win_start, win_bytes = now, 0
                if total and prog["downloaded"] != total:
                    raise DownloadError(f"Incomplete download ({prog['downloaded']} of {total} bytes)")
            if final.exists():  # someone created it meanwhile
                final = unique_path(folder, name)
            part.rename(final)
        except BaseException:
            if part.exists():
                part.unlink()
            raise
        self.db.update(item_id, status=D.COMPLETED, error=None, final_path=str(final), finished_at=time.time())
        log.info("Completed %s -> %s", item["name"], final)
