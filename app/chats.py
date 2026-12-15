"""Conversation persistence (one JSON file per chat)."""
from __future__ import annotations

import json
import re
import threading
import time
import uuid

from . import config

_lock = threading.Lock()


def _path(chat_id: str):
    if not re.fullmatch(r"[a-f0-9]{8,32}", chat_id or ""):
        raise ValueError("Invalid chat id")
    return config.CHATS_DIR / f"{chat_id}.json"


def create(title: str = "New chat") -> dict:
    chat = {"id": uuid.uuid4().hex[:16], "title": title, "created_at": time.time(), "updated_at": time.time(), "messages": []}
    save(chat)
    return chat


def save(chat: dict) -> None:
    with _lock:
        _path(chat["id"]).write_text(json.dumps(chat, ensure_ascii=False), "utf-8")


def get(chat_id: str) -> dict | None:
    try:
        p = _path(chat_id)
    except ValueError:
        return None
    return json.loads(p.read_text("utf-8")) if p.exists() else None


def delete(chat_id: str) -> bool:
    try:
        p = _path(chat_id)
    except ValueError:
        return False
    existed = p.exists()
    p.unlink(missing_ok=True)
    return existed


def list_all() -> list[dict]:
    out = []
    for p in config.CHATS_DIR.glob("*.json"):
        try:
            c = json.loads(p.read_text("utf-8"))
            out.append({"id": c["id"], "title": c["title"], "updated_at": c["updated_at"], "count": len(c["messages"])})
        except Exception:
            continue
    return sorted(out, key=lambda c: c["updated_at"], reverse=True)


def append(chat_id: str, *messages: dict) -> dict | None:
    chat = get(chat_id)
    if chat is None:
        return None
    chat["messages"].extend(messages)
    chat["updated_at"] = time.time()
    if chat["title"] == "New chat":
        first_user = next((m["content"] for m in chat["messages"] if m["role"] == "user"), "")
        if first_user:
            chat["title"] = (first_user[:60] + ("…" if len(first_user) > 60 else "")).replace("\n", " ")
    save(chat)
    return chat
