"""FastAPI app: REST API + static single-page UI."""
from __future__ import annotations

import asyncio
import logging
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import db as D
from .webshare import Webshare, parse_ident
from .worker import Worker, clean_folder, safe_folder

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

CONFIG_DIR = Path(os.environ.get("CONFIG_DIR", "/config"))
DOWNLOAD_ROOT = Path(os.environ.get("DOWNLOAD_ROOT", "/downloads"))
STATIC = Path(__file__).parent / "static"

CONFIG_DIR.mkdir(parents=True, exist_ok=True)
DOWNLOAD_ROOT.mkdir(parents=True, exist_ok=True)

db = D.DB(str(CONFIG_DIR / "webshare-dl.db"))
ws = Webshare()
worker = Worker(db, ws, DOWNLOAD_ROOT)
_bg: set[asyncio.Task] = set()


def spawn(coro) -> None:
    t = asyncio.create_task(coro)
    _bg.add(t)
    t.add_done_callback(_bg.discard)


@asynccontextmanager
async def lifespan(app: FastAPI):
    for item_id in worker.recover():
        spawn(worker.validate(item_id, None))
    task = asyncio.create_task(worker.run())
    yield
    task.cancel()
    await ws.close()


app = FastAPI(title="Webshare Download Manager", lifespan=lifespan)


# ---------- models ----------
class AddRequest(BaseModel):
    urls: str
    folder: str = ""
    password: str = ""


class PatchRequest(BaseModel):
    folder: Optional[str] = None
    password: Optional[str] = None


class ReorderRequest(BaseModel):
    ids: list[int]


class PauseRequest(BaseModel):
    paused: bool


class SettingsRequest(BaseModel):
    ws_username: str = ""
    ws_password: Optional[str] = None  # None = keep current
    max_retries: int = 10


# ---------- helpers ----------
def _check_folder(folder: str) -> str:
    try:
        safe_folder(DOWNLOAD_ROOT, folder)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return clean_folder(folder)


def _item_or_404(item_id: int) -> dict:
    item = db.get(item_id)
    if not item:
        raise HTTPException(404, "Item not found")
    return item


def _public(item: dict) -> dict:
    out = {k: v for k, v in item.items() if k != "pw_hash"}
    out["has_password"] = bool(item.get("pw_hash"))
    p = worker.progress.get(item["id"])
    if p:
        out["progress"] = dict(p)
        if p.get("speed") and p.get("total"):
            out["progress"]["eta"] = max(0, (p["total"] - p["downloaded"]) / p["speed"])
    return out


# ---------- routes ----------
@app.get("/")
async def index():
    return FileResponse(STATIC / "index.html")


@app.get("/icon.svg")
async def icon():
    return FileResponse(STATIC / "icon.svg", media_type="image/svg+xml")


@app.get("/icon.png")
async def icon_png():
    return FileResponse(STATIC / "icon.png", media_type="image/png")


@app.get("/api/state")
async def state():
    return {
        "items": [_public(i) for i in db.all_items()],
        "paused": db.get_setting("paused") == "1",
        "cooldown_until": worker.next_start_after if worker.next_start_after > time.time() else None,
        "last_folder": db.get_setting("last_folder"),
        "now": time.time(),
    }


@app.post("/api/items")
async def add_items(req: AddRequest):
    folder = _check_folder(req.folder)
    added, invalid = [], []
    for line in req.urls.splitlines():
        line = line.strip()
        if not line:
            continue
        ident = parse_ident(line)
        if not ident:
            invalid.append(line)
            continue
        item_id = db.add_item(line, ident, folder)
        added.append(item_id)
        spawn(worker.validate(item_id, req.password or None))
    db.set_setting("last_folder", folder)
    return {"added": added, "invalid": invalid}


@app.patch("/api/items/{item_id}")
async def patch_item(item_id: int, req: PatchRequest):
    item = _item_or_404(item_id)
    if req.folder is not None:
        if item["status"] in (*D.ACTIVE, D.COMPLETED):
            raise HTTPException(409, "Folder can only be changed before the download starts")
        db.update(item_id, folder=_check_folder(req.folder))
    if req.password is not None:
        if item["status"] not in (D.NEEDS_PASSWORD, D.FAILED, D.QUEUED):
            raise HTTPException(409, "Password can't be changed now")
        db.update(item_id, attempts=0, finished_at=None)
        spawn(worker.validate(item_id, req.password))
    return {"ok": True}


@app.delete("/api/items/{item_id}")
async def delete_item(item_id: int):
    item = _item_or_404(item_id)
    worker.cancel(item_id)
    db.delete(item_id)
    # The worker removes its own .part file on cancel; this is a safety net.
    if item["status"] != D.COMPLETED and item.get("final_path"):
        part = Path(item["final_path"] + ".part")
        if part.exists() and item["status"] not in D.ACTIVE:
            part.unlink()
    return {"ok": True}


@app.post("/api/items/{item_id}/retry")
async def retry_item(item_id: int):
    item = _item_or_404(item_id)
    if item["status"] != D.FAILED:
        raise HTTPException(409, "Only failed items can be retried")
    db.update(item_id, attempts=0, error=None, finished_at=None)
    if item["name"] is None or (item["error"] or "").startswith("Could not check link"):
        spawn(worker.validate(item_id, None))
    else:
        db.update(item_id, status=D.QUEUED)
        worker.poke()
    return {"ok": True}


@app.post("/api/reorder")
async def reorder(req: ReorderRequest):
    db.reorder(req.ids)
    return {"ok": True}


@app.post("/api/pause")
async def pause(req: PauseRequest):
    db.set_setting("paused", "1" if req.paused else "0")
    worker.poke()
    return {"paused": req.paused}


@app.post("/api/clear-completed")
async def clear_completed():
    db.clear_completed()
    return {"ok": True}


@app.get("/api/folders")
async def folders():
    out: list[str] = []
    root = DOWNLOAD_ROOT
    for dirpath, dirnames, _ in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        rel = Path(dirpath).relative_to(root)
        if len(rel.parts) >= 3:
            dirnames[:] = []
        if rel.parts:
            out.append(rel.as_posix())
        if len(out) >= 1000:
            break
    return {"folders": out}


@app.get("/api/settings")
async def get_settings():
    return {
        "ws_username": db.get_setting("ws_username"),
        "has_password": bool(db.get_setting("ws_password")),
        "max_retries": int(db.get_setting("max_retries") or 10),
    }


@app.put("/api/settings")
async def put_settings(req: SettingsRequest):
    if not 1 <= req.max_retries <= 100:
        raise HTTPException(400, "Max retries must be between 1 and 100")
    db.set_setting("max_retries", str(req.max_retries))
    db.set_setting("ws_username", req.ws_username.strip())
    if req.ws_password is not None:
        db.set_setting("ws_password", req.ws_password)
    if not req.ws_username.strip():
        db.set_setting("ws_password", "")
    worker.forget_token()

    user, pw = db.get_setting("ws_username"), db.get_setting("ws_password")
    if not user or not pw:
        return {"login": "anonymous", "message": "No account set, downloading anonymously."}
    try:
        await ws.login(user, pw)
        return {"login": "ok", "message": "Logged in to Webshare."}
    except Exception as e:
        return {"login": "error", "message": f"Login failed: {e}. Downloads will continue anonymously."}
