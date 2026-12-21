"""
Isolated local data storage for Silicon Living Room.
All runtime logs, per-agent memories, mute state, and board snapshots live under `<repo>/data/` (gitignored).
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
MEMORIES_DIR = DATA_DIR / "memories"
ROOM_LOG_FILE = DATA_DIR / "room_log.jsonl"
MUTED_AGENTS_FILE = DATA_DIR / "muted_agents.json"
GOMOKU_SNAPSHOT_FILE = DATA_DIR / "gomoku_snapshot.json"

_lock = threading.Lock()


def ensure_files() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    MEMORIES_DIR.mkdir(parents=True, exist_ok=True)
    if not ROOM_LOG_FILE.exists():
        ROOM_LOG_FILE.write_text("", encoding="utf-8")


def _safe_scope_id(scope: str) -> str:
    clean = "".join(ch for ch in str(scope).lower() if ch.isalnum() or ch in ("-", "_"))
    return clean or "default"


def _memory_file(scope: str) -> Path:
    return MEMORIES_DIR / f"{_safe_scope_id(scope)}.md"


def read_memory(scope: str) -> str:
    ensure_files()
    f = _memory_file(scope)
    if f.exists():
        return f.read_text(encoding="utf-8-sig")
    return ""


def write_memory(scope: str, content: str) -> Dict[str, Any]:
    ensure_files()
    f = _memory_file(scope)
    with _lock:
        tmp = f.with_suffix(".tmp")
        tmp.write_text(content, encoding="utf-8")
        tmp.replace(f)
    return get_memory_meta(scope)


def get_memory_meta(scope: str) -> Dict[str, Any]:
    sc = _safe_scope_id(scope)
    f = _memory_file(sc)
    text = read_memory(sc)
    return {
        "scope": sc,
        "content": text,
        "chars": len(text),
        "lines": len(text.splitlines()),
        "path": str(f.relative_to(ROOT)),
        "updatedAt": (
            time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(f.stat().st_mtime))
            if f.exists()
            else ""
        ),
    }


def append_message(
    sender: str,
    sender_name: str,
    text: str,
    meta: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    ensure_files()
    msg: Dict[str, Any] = {
        "id": uuid.uuid4().hex[:12],
        "sender": sender,
        "senderName": sender_name,
        "text": text.strip(),
        "ts": time.time(),
        "timeStr": time.strftime("%H:%M:%S", time.localtime()),
        "meta": meta or {},
    }
    with _lock:
        with ROOM_LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(json.dumps(msg, ensure_ascii=False) + "\n")
    return msg


def list_messages(limit: int = 80) -> List[Dict[str, Any]]:
    ensure_files()
    with _lock:
        lines = ROOM_LOG_FILE.read_text(encoding="utf-8-sig").splitlines()
    out: List[Dict[str, Any]] = []
    for line in lines[-limit:]:
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except Exception:
            continue
    return out


def clear_messages() -> None:
    ensure_files()
    with _lock:
        ROOM_LOG_FILE.write_text("", encoding="utf-8")


def format_recent_transcript(messages: List[Dict[str, Any]], max_items: int = 16) -> str:
    recent = [m for m in messages if m.get("sender") != "system"][-max_items:]
    if not recent:
        return "(No messages yet)"
    return "\n".join(
        f"[{m.get('timeStr', '')}] {m.get('senderName', m.get('sender'))}: {m.get('text', '')}"
        for m in recent
    )


def read_muted_agents(valid_ids: List[str]) -> Dict[str, str]:
    ensure_files()
    try:
        if MUTED_AGENTS_FILE.exists():
            data = json.loads(MUTED_AGENTS_FILE.read_text(encoding="utf-8-sig"))
            if isinstance(data, dict):
                return {str(k): str(v) for k, v in data.items() if k in valid_ids}
    except Exception:
        pass
    return {}


def write_muted_agents(muted: Dict[str, str], valid_ids: List[str]) -> Dict[str, str]:
    ensure_files()
    clean = {str(k): str(v) for k, v in muted.items() if k in valid_ids}
    with _lock:
        tmp = MUTED_AGENTS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(MUTED_AGENTS_FILE)
    return clean
