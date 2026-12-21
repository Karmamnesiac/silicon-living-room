"""
Configuration loader for Silicon Living Room.
- Loads optional `.env` from repository root into process env (without overriding existing vars).
- Reads `CHATROOM_CONFIG` or `config.json` (falling back to `config.example.json`).
- Expands `${ENV_VAR}` placeholders cleanly so secrets stay out of versioned config files.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent
ENV_VAR_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def load_dotenv(env_path: Path | None = None) -> None:
    target = env_path or (ROOT / ".env")
    if not target.exists():
        return
    try:
        for raw_line in target.read_text(encoding="utf-8-sig").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = val
    except Exception:
        pass


def _expand_env(obj: Any) -> Any:
    if isinstance(obj, str):
        return ENV_VAR_RE.sub(lambda m: os.environ.get(m.group(1), ""), obj)
    if isinstance(obj, list):
        return [_expand_env(x) for x in obj]
    if isinstance(obj, dict):
        return {k: _expand_env(v) for k, v in obj.items()}
    return obj


class RoomConfig:
    def __init__(self, raw: Dict[str, Any], source_path: Path) -> None:
        self.source_path = source_path
        self.room_title: str = str(raw.get("roomTitle") or "Silicon Living Room")
        user_raw = raw.get("user") or {}
        self.user: Dict[str, str] = {
            "id": "user",
            "name": str(user_raw.get("name") or "Host"),
            "badge": str(user_raw.get("badge") or (str(user_raw.get("name") or "H")[0].upper())),
        }
        self.default_auto_turns: int = max(1, min(10, int(raw.get("defaultAutoTurns") or 3)))

        agents_raw = raw.get("agents") or []
        if not isinstance(agents_raw, list) or len(agents_raw) < 1:
            raise ValueError("config.json must define at least 1 agent in `agents`")

        self.agents: List[Dict[str, Any]] = []
        seen_ids = set()
        for item in agents_raw:
            aid = str(item.get("id") or "").strip().lower()
            if not aid or aid == "user" or aid == "system" or aid in seen_ids:
                raise ValueError(f"Invalid or duplicate agent id: {aid!r}")
            seen_ids.add(aid)
            name = str(item.get("name") or aid.title()).strip()
            aliases = [str(a).strip() for a in (item.get("mentionAliases") or []) if str(a).strip()]
            if aid not in [a.lower() for a in aliases]:
                aliases.append(aid)
            if name not in aliases:
                aliases.append(name)

            self.agents.append(
                {
                    "id": aid,
                    "name": name,
                    "title": str(item.get("title") or "AI Partner"),
                    "avatar": str(item.get("avatar") or f"/static/avatars/{aid}.svg"),
                    "color": str(item.get("color") or "#7cc8ff"),
                    "accent": str(item.get("accent") or "#c4b5fd"),
                    "mentionAliases": aliases,
                    "provider": str(item.get("provider") or "mock").strip().lower(),
                    "persona": str(item.get("persona") or f"You are {name}, a friendly AI partner in a group chat."),
                    "openai": dict(item.get("openai") or {}),
                    "cli": dict(item.get("cli") or {}),
                }
            )

        self.agent_ids: List[str] = [a["id"] for a in self.agents]
        self.agent_map: Dict[str, Dict[str, Any]] = {a["id"]: a for a in self.agents}
        self.valid_players: List[str] = ["user"] + self.agent_ids
        self.player_names: Dict[str, str] = {"user": self.user["name"], **{a["id"]: a["name"] for a in self.agents}}

    def public_dict(self) -> Dict[str, Any]:
        """Safe config payload for frontend rendering (zero secrets)."""
        return {
            "roomTitle": self.room_title,
            "user": dict(self.user),
            "defaultAutoTurns": self.default_auto_turns,
            "agents": [
                {
                    "id": a["id"],
                    "name": a["name"],
                    "title": a["title"],
                    "avatar": a["avatar"],
                    "color": a["color"],
                    "accent": a["accent"],
                    "provider": a["provider"],
                }
                for a in self.agents
            ],
        }


def load_config() -> RoomConfig:
    load_dotenv()
    override = os.environ.get("CHATROOM_CONFIG", "").strip()
    candidates = [
        Path(override) if override else None,
        ROOT / "config.json",
        ROOT / "config.example.json",
    ]
    chosen = next((p for p in candidates if p and p.exists()), None)
    if not chosen:
        raise FileNotFoundError("No config.json or config.example.json found")
    raw = json.loads(chosen.read_text(encoding="utf-8-sig"))
    expanded = _expand_env(raw)
    return RoomConfig(expanded, chosen)


CONFIG = load_config()
