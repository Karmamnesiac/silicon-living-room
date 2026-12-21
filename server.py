"""
Silicon Living Room (硅基小客厅) — Open-Source Multi-Agent Group Chat & Tabletop Playground
- FastAPI + SSE real-time push
- Config-driven pluggable agents (Demo Mock / OpenAI-Compatible API / Codex CLI / Hermes CLI / Claude CLI / Custom CLI)
- Per-agent isolated Markdown memory notebooks with one-click AI compression
- Built-in Gomoku (15x15) & Doudizhu (54-card) tables with hybrid fast-paced & per-turn LLM modes
- One-click member sleep toggle & automatic quota/rate-limit circuit breaker
"""
from __future__ import annotations

import asyncio
import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from engines import agent_runner, memory_store
from engines.config_loader import CONFIG, RoomConfig
from engines.game_manager import GameManager

ROOT = Path(__file__).resolve().parent
STATIC_DIR = ROOT / "static"
HOST = os.environ.get("CHATROOM_HOST", "127.0.0.1")
PORT = int(os.environ.get("CHATROOM_PORT", "3890"))

app = FastAPI(title=CONFIG.room_title)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


class RoomController:
    def __init__(self, cfg: RoomConfig) -> None:
        self.cfg = cfg
        self.subscribers: Set[asyncio.Queue] = set()
        self.active_task: Optional[asyncio.Task] = None
        self.stop_event = asyncio.Event()
        self.typing: Optional[str] = None
        self.max_auto_turns: int = cfg.default_auto_turns
        self.last_speaker: str = cfg.agent_ids[-1]
        self.remaining_turns: int = 0
        self.room_status: str = "idle"
        self.muted_agents: Dict[str, str] = memory_store.read_muted_agents(cfg.agent_ids)
        self.fail_counts: Dict[str, int] = {}

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=100)
        self.subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self.subscribers.discard(q)

    async def broadcast(self, event_type: str, payload: Dict[str, Any]) -> None:
        msg = f"event: {event_type}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
        dead = []
        for q in list(self.subscribers):
            try:
                q.put_nowait(msg)
            except asyncio.QueueFull:
                dead.append(q)
        for q in dead:
            self.subscribers.discard(q)

    def is_muted(self, agent_id: str) -> bool:
        return agent_id in self.muted_agents

    def active_speakers(self) -> List[str]:
        return [aid for aid in self.cfg.agent_ids if not self.is_muted(aid)]

    async def set_muted(self, agent_id: str, muted: bool, reason: str = "", announce: bool = True) -> None:
        if agent_id not in self.cfg.agent_map:
            raise ValueError(f"Unknown agent: {agent_id}")
        changed = False
        if muted:
            msg_reason = reason.strip() or "手动休眠保护"
            if self.muted_agents.get(agent_id) != msg_reason:
                self.muted_agents[agent_id] = msg_reason
                changed = True
        else:
            if agent_id in self.muted_agents:
                del self.muted_agents[agent_id]
                self.fail_counts[agent_id] = 0
                changed = True
        memory_store.write_muted_agents(self.muted_agents, self.cfg.agent_ids)
        await self.broadcast("status", self.get_status())
        if changed and announce:
            name = self.cfg.player_names[agent_id]
            text = (
                f"💤 {name} 已进入休眠保护（{self.muted_agents[agent_id]}），不再向其发起模型请求；点击顶栏「{name} 💤」可随时唤醒。"
                if muted
                else f"✨ {name} 已唤醒回归小客厅！"
            )
            sys_msg = memory_store.append_message("system", "系统", text)
            await self.broadcast("message", sys_msg)

    async def record_agent_fault(self, agent_id: str, err_text: str, immediate: bool = False) -> None:
        if agent_id not in self.cfg.agent_map or self.is_muted(agent_id):
            return
        self.fail_counts[agent_id] = self.fail_counts.get(agent_id, 0) + 1
        is_quota = immediate or ("QUOTA_LIMIT" in err_text) or agent_runner.is_quota_or_rate_error(err_text)
        if is_quota or self.fail_counts[agent_id] >= 2:
            reason = "检测到额度/限流限制，自动熔断保护" if is_quota else "连续 2 次响应失败，自动熔断保护"
            await self.set_muted(agent_id, True, reason=reason, announce=True)

    def get_status(self) -> Dict[str, Any]:
        agent_statuses: Dict[str, Dict[str, Any]] = {}
        for agent in self.cfg.agents:
            aid = agent["id"]
            st = dict(agent_runner.get_agent_engine_status(agent))
            st["muted"] = self.is_muted(aid)
            st["muteReason"] = self.muted_agents.get(aid, "")
            agent_statuses[aid] = st
        return {
            "roomStatus": self.room_status,
            "typing": self.typing,
            "maxAutoTurns": self.max_auto_turns,
            "remainingTurns": self.remaining_turns,
            "mutedAgents": dict(self.muted_agents),
            "agents": agent_statuses,
        }

    async def stop_current(self, reason: str = "") -> None:
        self.stop_event.set()
        if self.active_task and not self.active_task.done():
            self.active_task.cancel()
            try:
                await self.active_task
            except asyncio.CancelledError:
                pass
            except Exception:
                pass
        self.active_task = None
        self.typing = None
        self.remaining_turns = 0
        self.room_status = "paused" if reason else "idle"
        await self.broadcast("status", self.get_status())
        if reason:
            sys_msg = memory_store.append_message("system", "系统", reason)
            await self.broadcast("message", sys_msg)

    @staticmethod
    def _next_speaker(speaker: str, pool: List[str]) -> str:
        if not pool:
            return ""
        if speaker in pool:
            return pool[(pool.index(speaker) + 1) % len(pool)]
        return pool[0]

    def plan_speakers(self, user_text: str, turns: int) -> List[str]:
        hits: List[tuple[int, str]] = []
        for agent in self.cfg.agents:
            aliases = sorted(set(agent["mentionAliases"]), key=len, reverse=True)
            pat = r"@(?:" + "|".join(re.escape(a) for a in aliases) + r")"
            m = re.search(pat, user_text, re.IGNORECASE)
            if m:
                hits.append((m.start(), agent["id"]))
        hits.sort(key=lambda x: x[0])
        mentioned = [aid for _, aid in hits]
        has_all = bool(re.search(r"@(全体|all|everyone|大家|你们)", user_text, re.IGNORECASE))

        active_all = self.active_speakers()
        if not active_all:
            return []
        active_mentioned = [aid for aid in mentioned if aid in active_all]
        if mentioned and not active_mentioned and not has_all:
            return []

        if has_all:
            pool = list(active_all)
            first = active_mentioned[0] if active_mentioned else self._next_speaker(self.last_speaker, pool)
            count = max(len(pool), turns)
        elif len(active_mentioned) == 1:
            pool = list(active_all)
            first = active_mentioned[0]
            count = max(1, turns)
        elif len(active_mentioned) >= 2:
            pool = active_mentioned
            first = active_mentioned[0]
            count = max(len(active_mentioned), turns)
        else:
            pool = list(active_all)
            first = self._next_speaker(self.last_speaker, pool)
            count = max(1, turns)

        seq: List[str] = []
        cur = first
        for _ in range(count):
            seq.append(cur)
            cur = self._next_speaker(cur, pool)
        return seq

    async def start_sequence(self, speakers: List[str], initial_note: str = "") -> None:
        await self.stop_current()
        self.stop_event = asyncio.Event()
        self.room_status = "running"
        self.remaining_turns = len(speakers)
        await self.broadcast("status", self.get_status())
        self.active_task = asyncio.create_task(self._run_sequence(speakers, initial_note))

    async def _run_sequence(self, speakers: List[str], initial_note: str) -> None:
        try:
            for idx, speaker in enumerate(speakers):
                if self.stop_event.is_set() or self.is_muted(speaker):
                    continue
                self.remaining_turns = len(speakers) - idx
                self.typing = speaker
                await self.broadcast("status", self.get_status())

                if idx > 0:
                    await asyncio.sleep(1.3)
                    if self.stop_event.is_set() or self.is_muted(speaker):
                        break

                messages = memory_store.list_messages(limit=30)
                game_ctx = game_manager.get_chat_context_note()
                note = initial_note if idx == 0 else "请自然接住上面伙伴的话继续聊，保持轻松简短。"
                if game_ctx:
                    note = f"{game_ctx}\n{note}"

                try:
                    agent = self.cfg.agent_map[speaker]
                    reply_text = await agent_runner.generate_agent_reply(self.cfg, agent, messages, note)
                    msg = memory_store.append_message(speaker, agent["name"], reply_text)
                    self.fail_counts[speaker] = 0
                    self.last_speaker = speaker
                    await self.broadcast("message", msg)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    err_s = str(exc)
                    err_msg = memory_store.append_message("system", "系统", f"{self.cfg.player_names[speaker]} 发言失败：{err_s}")
                    await self.broadcast("message", err_msg)
                    await self.record_agent_fault(speaker, err_s)
                    break

            if not self.stop_event.is_set() and len(speakers) >= 2:
                done_msg = memory_store.append_message(
                    "system",
                    "系统",
                    f"本轮互聊已达上限（{len(speakers)} 轮）自动刹车，随时可插话或点「继续聊」～",
                )
                await self.broadcast("message", done_msg)
        finally:
            self.typing = None
            self.remaining_turns = 0
            if self.room_status == "running":
                self.room_status = "idle"
            await self.broadcast("status", self.get_status())


controller = RoomController(CONFIG)
game_manager = GameManager(CONFIG)
game_manager.bind_broadcaster(controller.broadcast)
game_manager.bind_mute_hooks(controller.is_muted, controller.record_agent_fault)


# Request schemas
class SendMessageReq(BaseModel):
    text: str
    turns: Optional[int] = None


class ContinueReq(BaseModel):
    turns: int = 3


class SettingsReq(BaseModel):
    maxAutoTurns: int


class AgentMuteReq(BaseModel):
    agent: str
    muted: bool
    reason: str = ""


class MemorySaveReq(BaseModel):
    scope: str
    content: str


class MemoryCompressReq(BaseModel):
    scope: str


class GameConfigReq(BaseModel):
    activeGame: Optional[str] = None
    aiMode: Optional[str] = None
    paused: Optional[bool] = None
    revealAll: Optional[bool] = None


class GomokuStartReq(BaseModel):
    black: str
    white: str


class GomokuMoveReq(BaseModel):
    r: int
    c: int


class DdzStartReq(BaseModel):
    players: List[str]
    revealAll: Optional[bool] = None


class DdzBidReq(BaseModel):
    score: int


class DdzPlayReq(BaseModel):
    cardIds: List[str]


@app.on_event("startup")
async def _on_startup() -> None:
    memory_store.ensure_files()
    game_manager.load_persisted_state()


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(str(STATIC_DIR / "index.html"))


@app.get("/favicon.ico")
async def favicon() -> FileResponse:
    return FileResponse(str(STATIC_DIR / "favicon.ico"), media_type="image/x-icon")


@app.get("/api/health")
async def api_health() -> Dict[str, Any]:
    st = controller.get_status()
    return {
        "ok": True,
        "port": PORT,
        "roomTitle": CONFIG.room_title,
        "agents": {aid: {"ready": info["ready"], "muted": info["muted"]} for aid, info in st["agents"].items()},
    }


@app.get("/api/init")
async def api_init() -> Dict[str, Any]:
    memories = {aid: memory_store.get_memory_meta(aid) for aid in CONFIG.agent_ids}
    return {
        "config": CONFIG.public_dict(),
        "messages": memory_store.list_messages(limit=80),
        "memories": memories,
        "status": controller.get_status(),
        "game": game_manager.get_state(),
    }


@app.get("/api/events")
async def api_events() -> StreamingResponse:
    q = controller.subscribe()

    async def gen():
        try:
            yield f"event: status\ndata: {json.dumps(controller.get_status(), ensure_ascii=False)}\n\n"
            yield f"event: game\ndata: {json.dumps(game_manager.get_state(), ensure_ascii=False)}\n\n"
            while True:
                try:
                    data = await asyncio.wait_for(q.get(), timeout=20.0)
                    yield data
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        except asyncio.CancelledError:
            pass
        finally:
            controller.unsubscribe(q)

    return StreamingResponse(gen(), media_type="text/event-stream")


@app.post("/api/messages")
async def api_send_message(req: SendMessageReq) -> Dict[str, Any]:
    text = req.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="消息不能为空")
    msg = memory_store.append_message("user", CONFIG.user["name"], text)
    await controller.broadcast("message", msg)

    turns = max(1, min(10, req.turns if req.turns is not None else controller.max_auto_turns))
    speakers = controller.plan_speakers(text, turns)
    if not speakers:
        sys_msg = memory_store.append_message("system", "系统", "💤 目标成员正在休眠保护中，未发起模型请求（点击顶栏胶囊可随时唤醒）。")
        await controller.broadcast("message", sys_msg)
        return {"ok": True, "message": msg, "plannedSpeakers": []}

    await controller.start_sequence(speakers, initial_note=f"{CONFIG.user['name']} 刚刚发话：「{text}」")
    return {"ok": True, "message": msg, "plannedSpeakers": speakers}


@app.post("/api/continue")
async def api_continue(req: ContinueReq) -> Dict[str, Any]:
    turns = max(1, min(9, req.turns))
    pool = controller.active_speakers()
    if not pool:
        sys_msg = memory_store.append_message("system", "系统", "💤 所有成员都在休眠保护中，点击顶栏胶囊唤醒后再继续聊～")
        await controller.broadcast("message", sys_msg)
        return {"ok": True, "plannedSpeakers": []}
    cur = controller._next_speaker(controller.last_speaker, pool)
    speakers: List[str] = []
    for _ in range(turns):
        speakers.append(cur)
        cur = controller._next_speaker(cur, pool)
    await controller.start_sequence(speakers, initial_note=f"{CONFIG.user['name']} 点了「继续聊」，请自然延续上面的话题。")
    return {"ok": True, "plannedSpeakers": speakers}


@app.post("/api/stop")
async def api_stop() -> Dict[str, Any]:
    await controller.stop_current(f"{CONFIG.user['name']} 已按停本轮对话 ⏹")
    return {"ok": True}


@app.post("/api/settings")
async def api_settings(req: SettingsReq) -> Dict[str, Any]:
    controller.max_auto_turns = max(1, min(10, req.maxAutoTurns))
    await controller.broadcast("status", controller.get_status())
    return {"ok": True, "maxAutoTurns": controller.max_auto_turns}


@app.post("/api/agent/mute")
async def api_agent_mute(req: AgentMuteReq) -> Dict[str, Any]:
    try:
        await controller.set_muted(req.agent, req.muted, reason=req.reason, announce=True)
        return {"ok": True, "status": controller.get_status()}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/clear")
async def api_clear() -> Dict[str, Any]:
    await controller.stop_current()
    memory_store.clear_messages()
    sys_msg = memory_store.append_message("system", "系统", "已清空聊天流（右侧各成员的隔离记忆本完整保留 ✨）")
    await controller.broadcast("clear", {"message": sys_msg})
    return {"ok": True}


@app.put("/api/memory")
async def api_save_memory(req: MemorySaveReq) -> Dict[str, Any]:
    if req.scope not in CONFIG.agent_map:
        raise HTTPException(status_code=400, detail="Unknown memory scope")
    meta = memory_store.write_memory(req.scope, req.content)
    await controller.broadcast("memory", meta)
    return {"ok": True, "memory": meta}


@app.post("/api/memory/compress")
async def api_compress_memory(req: MemoryCompressReq) -> Dict[str, Any]:
    if req.scope not in CONFIG.agent_map:
        raise HTTPException(status_code=400, detail="Unknown memory scope")
    agent = CONFIG.agent_map[req.scope]
    messages = memory_store.list_messages(limit=60)
    try:
        compressed = await agent_runner.compress_agent_memory(CONFIG, agent, messages)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    meta = memory_store.write_memory(req.scope, compressed)
    await controller.broadcast("memory", meta)
    sys_msg = memory_store.append_message("system", "系统", f"✨ {agent['name']} 已把近期聊天提炼整理进专属隔离记忆本")
    await controller.broadcast("message", sys_msg)
    return {"ok": True, "memory": meta}


# Mini-Game Routes
@app.get("/api/game/state")
async def api_game_state() -> Dict[str, Any]:
    return game_manager.get_state()


@app.post("/api/game/config")
async def api_game_config(req: GameConfigReq) -> Dict[str, Any]:
    state = await game_manager.set_config(
        active_game=req.activeGame,
        ai_mode=req.aiMode,
        paused=req.paused,
        reveal_all=req.revealAll,
    )
    return {"ok": True, "game": state}


@app.post("/api/game/gomoku/start")
async def api_gomoku_start(req: GomokuStartReq) -> Dict[str, Any]:
    try:
        return {"ok": True, "game": await game_manager.start_gomoku(req.black, req.white)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/game/gomoku/move")
async def api_gomoku_move(req: GomokuMoveReq) -> Dict[str, Any]:
    try:
        return {"ok": True, "game": await game_manager.user_gomoku_move(req.r, req.c)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/game/gomoku/stop")
async def api_gomoku_stop() -> Dict[str, Any]:
    return {"ok": True, "game": await game_manager.stop_gomoku()}


@app.post("/api/game/ddz/start")
async def api_ddz_start(req: DdzStartReq) -> Dict[str, Any]:
    try:
        return {"ok": True, "game": await game_manager.start_doudizhu(req.players, reveal_all=req.revealAll)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/game/ddz/bid")
async def api_ddz_bid(req: DdzBidReq) -> Dict[str, Any]:
    try:
        return {"ok": True, "game": await game_manager.user_ddz_bid(req.score)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/game/ddz/play")
async def api_ddz_play(req: DdzPlayReq) -> Dict[str, Any]:
    try:
        return {"ok": True, "game": await game_manager.user_ddz_play(req.cardIds)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/game/ddz/pass")
async def api_ddz_pass() -> Dict[str, Any]:
    try:
        return {"ok": True, "game": await game_manager.user_ddz_pass()}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/game/ddz/hint")
async def api_ddz_hint() -> Dict[str, Any]:
    return game_manager.get_user_ddz_hint()


@app.post("/api/game/ddz/stop")
async def api_ddz_stop() -> Dict[str, Any]:
    return {"ok": True, "game": await game_manager.stop_doudizhu()}


def main() -> None:
    memory_store.ensure_files()
    print(f"Silicon Living Room running at http://{HOST}:{PORT} (config: {CONFIG.source_path.name})")
    uvicorn.run(app, host=HOST, port=PORT, log_level="warning")


if __name__ == "__main__":
    main()
