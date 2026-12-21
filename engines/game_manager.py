"""
GameManager for Silicon Living Room (OSS Edition).
Coordinates Gomoku & Doudizhu with hybrid fast-paced mode, optional LLM-every-turn mode,
live chat banter, snapshot persistence, and strict mute/quota circuit-breaker protection.
"""
from __future__ import annotations

import asyncio
import json
import random
import re
import time
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from . import agent_runner, memory_store
from .config_loader import RoomConfig
from .doudizhu_game import DoudizhuGame, format_cards_short
from .gomoku_game import GomokuGame

BroadcastFn = Callable[[str, Dict[str, Any]], Awaitable[None]]
IsMutedFn = Callable[[str], bool]
OnFaultFn = Callable[[str, str, bool], Awaitable[None]]


class GameManager:
    def __init__(self, cfg: RoomConfig) -> None:
        self.cfg = cfg
        self.active_game: str = "none"
        self.ai_mode: str = "hybrid"
        self.paused: bool = False
        self.ai_thinking: Optional[str] = None
        self.last_banner: str = ""

        self.gomoku = GomokuGame(cfg.valid_players, cfg.player_names)
        self.doudizhu = DoudizhuGame(cfg.valid_players, cfg.player_names)

        self._broadcast: Optional[BroadcastFn] = None
        self._is_muted: Optional[IsMutedFn] = None
        self._on_fault: Optional[OnFaultFn] = None
        self._loop_task: Optional[asyncio.Task] = None
        self._banter_tasks: set[asyncio.Task] = set()
        self._banter_lock = asyncio.Lock()
        self._last_banter_ts: float = 0.0

    def name_of(self, pid: str) -> str:
        return self.cfg.player_names.get(pid, pid)

    def bind_broadcaster(self, fn: BroadcastFn) -> None:
        self._broadcast = fn

    def bind_mute_hooks(self, is_muted_fn: IsMutedFn, on_fault_fn: OnFaultFn) -> None:
        self._is_muted = is_muted_fn
        self._on_fault = on_fault_fn

    def _save_gomoku_snapshot(self) -> None:
        try:
            snap = memory_store.GOMOKU_SNAPSHOT_FILE
            snap.parent.mkdir(parents=True, exist_ok=True)
            tmp = snap.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.gomoku.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(snap)
        except Exception:
            pass

    def load_persisted_state(self) -> None:
        try:
            snap = memory_store.GOMOKU_SNAPSHOT_FILE
            if not snap.exists():
                return
            data = json.loads(snap.read_text(encoding="utf-8-sig"))
            if isinstance(data, dict) and data.get("status") == "playing" and int(data.get("moveCount", 0)) > 0:
                if self.gomoku.restore_from_dict(data):
                    self.active_game = "gomoku"
                    self.paused = True
                    self.last_banner = f"已恢复第 {len(self.gomoku.moves)} 手残局（已暂停，点「继续」恢复对弈）"
        except Exception:
            pass

    async def _emit(self, event_type: str, payload: Dict[str, Any]) -> None:
        if self._broadcast:
            await self._broadcast(event_type, payload)

    async def _emit_game(self) -> None:
        await self._emit("game", self.get_state())

    async def _post_system(self, text: str) -> None:
        msg = memory_store.append_message("system", "系统", text)
        await self._emit("message", msg)

    def get_state(self) -> Dict[str, Any]:
        return {
            "activeGame": self.active_game,
            "aiMode": self.ai_mode,
            "paused": self.paused,
            "aiThinking": self.ai_thinking,
            "lastBanner": self.last_banner,
            "gomoku": self.gomoku.to_dict(),
            "doudizhu": self.doudizhu.to_dict(),
        }

    def get_chat_context_note(self) -> str:
        if self.active_game == "gomoku" and self.gomoku.status != "idle":
            return f"【客厅棋局背景】{self.gomoku.format_summary_for_llm()}｜当前状态：{self.gomoku.status}"
        if self.active_game == "doudizhu" and self.doudizhu.status != "idle":
            return f"【客厅牌局背景】{self.doudizhu.format_summary_for_llm()}"
        return ""

    async def _stop_loop(self) -> None:
        if self._loop_task and not self._loop_task.done():
            self._loop_task.cancel()
            try:
                await self._loop_task
            except asyncio.CancelledError:
                pass
            except Exception:
                pass
        self._loop_task = None
        self.ai_thinking = None

    def _ensure_loop(self) -> None:
        if self.paused:
            return
        if self._loop_task and not self._loop_task.done():
            return
        self._loop_task = asyncio.create_task(self._ai_driver_loop())

    async def set_config(
        self,
        active_game: Optional[str] = None,
        ai_mode: Optional[str] = None,
        paused: Optional[bool] = None,
        reveal_all: Optional[bool] = None,
    ) -> Dict[str, Any]:
        if active_game in ("none", "gomoku", "doudizhu"):
            self.active_game = active_game
        if ai_mode in ("hybrid", "llm_every_turn"):
            self.ai_mode = ai_mode
        if reveal_all is not None:
            self.doudizhu.reveal_all = bool(reveal_all)
        if paused is not None:
            self.paused = bool(paused)
            if self.paused:
                await self._stop_loop()
            else:
                self._ensure_loop()
        await self._emit_game()
        return self.get_state()

    def _is_agent_ready(self, agent_id: str) -> bool:
        if agent_id not in self.cfg.agent_map:
            return False
        if self._is_muted and self._is_muted(agent_id):
            return False
        return bool(agent_runner.get_agent_engine_status(self.cfg.agent_map[agent_id]).get("ready"))

    async def _call_agent(self, agent_id: str, prompt_note: str) -> str:
        if self._is_muted and self._is_muted(agent_id):
            raise RuntimeError(f"{self.name_of(agent_id)}正在休眠保护中")
        agent = self.cfg.agent_map[agent_id]
        messages = memory_store.list_messages(limit=18)
        try:
            return await agent_runner.generate_agent_reply(self.cfg, agent, messages, prompt_note)
        except Exception as exc:
            err_s = str(exc)
            is_quota = "QUOTA_LIMIT" in err_s or agent_runner.is_quota_or_rate_error(err_s)
            if self._on_fault:
                await self._on_fault(agent_id, err_s, is_quota)
            raise

    def _schedule_banter(self, agent_id: str, scene_note: str, force: bool = False) -> None:
        if not self._is_agent_ready(agent_id):
            return
        now = time.monotonic()
        if not force and (now - self._last_banter_ts) < 7.0:
            return

        async def _worker() -> None:
            async with self._banter_lock:
                if not force and (time.monotonic() - self._last_banter_ts) < 6.0:
                    return
                self._last_banter_ts = time.monotonic()
                try:
                    reply = await asyncio.wait_for(
                        self._call_agent(
                            agent_id,
                            f"{scene_note}\n（这是小客厅游戏里的自然互动，简短说 1~2 句，自然有代入感，不要重复规则。）",
                        ),
                        timeout=32.0,
                    )
                    if reply and reply.strip():
                        msg = memory_store.append_message(agent_id, self.name_of(agent_id), reply.strip(), meta={"game": self.active_game})
                        await self._emit("message", msg)
                except Exception:
                    pass

        t = asyncio.create_task(_worker())
        self._banter_tasks.add(t)
        t.add_done_callback(lambda fut: self._banter_tasks.discard(fut))

    async def _llm_pick_candidate(self, agent_id: str, game_summary: str, candidates_text: str, max_idx: int) -> Tuple[int, str]:
        if not self._is_agent_ready(agent_id):
            return 1, ""
        prompt = (
            f"【你正在小客厅玩游戏，现在轮到你行动】\n"
            f"{game_summary}\n"
            f"以下 {max_idx} 个合法候选方案**已随机打乱编号（并不按强弱排序）**：\n{candidates_text}\n\n"
            f"请完全按**你自己的性格、直觉与棋风/牌风**自主挑选最合你心意的编号（不要盲选 1 号，绝杀或必堵时果断出手）。\n"
            f"请严格按下面两行格式回复：\n"
            f"CHOICE: <填一个数字 1~{max_idx}>\n"
            f"SAY: <配合你这一步的简短台词，1句话即可>"
        )
        try:
            raw = await asyncio.wait_for(self._call_agent(agent_id, prompt), timeout=45.0)
        except Exception:
            return 1, ""

        idx = 1
        say = ""
        m_idx = re.search(r"CHOICE\s*[:：]\s*(\d+)", raw, re.IGNORECASE)
        if m_idx:
            cand = int(m_idx.group(1))
            if 1 <= cand <= max_idx:
                idx = cand
        m_say = re.search(r"SAY\s*[:：]\s*(.+)", raw, re.IGNORECASE | re.DOTALL)
        if m_say:
            say = m_say.group(1).strip().splitlines()[0].strip()
        elif not m_idx:
            say = raw.strip().splitlines()[0].strip()[:120]
        return idx, say

    def _pick_banter_speaker(self, preferred: List[str]) -> Optional[str]:
        for p in preferred:
            if self._is_agent_ready(p):
                return p
        ready = [a for a in self.cfg.agent_ids if self._is_agent_ready(a)]
        return random.choice(ready) if ready else None

    # Gomoku
    async def start_gomoku(self, black: str, white: str) -> Dict[str, Any]:
        await self._stop_loop()
        self.active_game = "gomoku"
        self.paused = False
        self.gomoku.start(black, white)
        self._save_gomoku_snapshot()
        self.last_banner = f"⚫ 五子棋开局：{self.name_of(black)}(黑先) vs {self.name_of(white)}(白)"
        await self._post_system(self.last_banner)
        await self._emit_game()

        speaker = self._pick_banter_speaker([black, white] + self.cfg.agent_ids)
        if speaker:
            role_txt = "你是执黑先手" if speaker == black else ("你是执白后手" if speaker == white else "你在旁边围观")
            self._schedule_banter(
                speaker,
                f"五子棋刚开局！黑方 {self.name_of(black)} 对阵 白方 {self.name_of(white)}，{role_txt}，来一句开局宣言吧！",
                force=True,
            )
        self._ensure_loop()
        return self.get_state()

    async def stop_gomoku(self) -> Dict[str, Any]:
        await self._stop_loop()
        self.gomoku.reset()
        self._save_gomoku_snapshot()
        self.last_banner = "五子棋已结束重置"
        await self._emit_game()
        return self.get_state()

    async def user_gomoku_move(self, r: int, c: int) -> Dict[str, Any]:
        res = self.gomoku.apply_move("user", r, c)
        await self._handle_gomoku_post_move(res, spoken_already=False)
        self._ensure_loop()
        return self.get_state()

    async def _handle_gomoku_post_move(self, res: Dict[str, Any], spoken_already: bool) -> None:
        mv = res["move"]
        hl = res["highlight"]
        if hl == "win":
            self.last_banner = f"🏆 五子棋决出胜负：{mv['playerName']} 在 {mv['coord']} 五连制胜！"
            await self._post_system(self.last_banner)
            speaker = self._pick_banter_speaker([mv["player"], self.gomoku.black, self.gomoku.white])
            if speaker and not spoken_already:
                self._schedule_banter(
                    speaker,
                    f"五子棋刚刚结束！{mv['playerName']} 在 {mv['coord']} 连成五子获胜！发表一句赛后感言吧～",
                    force=True,
                )
        elif hl == "draw":
            self.last_banner = "🤝 五子棋下满平局！"
            await self._post_system(self.last_banner)
        elif hl == "lethal_threat":
            self.last_banner = f"🔥 {mv['playerName']} 落子 {mv['coord']}，走出致命杀棋！"
            if not spoken_already and self.ai_mode == "hybrid":
                speaker = self._pick_banter_speaker([self.gomoku.current_player or "", mv["player"]])
                if speaker:
                    self._schedule_banter(speaker, f"五子棋激战中！{mv['playerName']} 刚在 {mv['coord']} 走出强攻杀棋，快回应一句！")
        elif hl == "critical_block":
            self.last_banner = f"🛡️ {mv['playerName']} 落子 {mv['coord']}，惊险堵住活四！"
            if not spoken_already and self.ai_mode == "hybrid":
                speaker = self._pick_banter_speaker([mv["player"]])
                if speaker:
                    self._schedule_banter(speaker, f"五子棋惊险一幕！你刚在 {mv['coord']} 及时堵住了对手的四连绝杀，感慨一句吧！")
        else:
            self.last_banner = f"第 {mv['step']} 手：{mv['playerName']} 落子 {mv['coord']}"
        self._save_gomoku_snapshot()
        await self._emit_game()

    # Doudizhu
    async def start_doudizhu(self, players: List[str], reveal_all: Optional[bool] = None) -> Dict[str, Any]:
        await self._stop_loop()
        self.active_game = "doudizhu"
        self.paused = False
        self.doudizhu.start(players, reveal_all=reveal_all)
        names = " × ".join(self.name_of(p) for p in self.doudizhu.players)
        self.last_banner = f"🃏 斗地主开桌：{names}（正在叫地主…）"
        await self._post_system(self.last_banner)
        await self._emit_game()

        speaker = self._pick_banter_speaker(self.doudizhu.players)
        if speaker:
            self._schedule_banter(speaker, f"斗地主刚发完牌！本桌玩家：{names}。准备叫地主啦，说一句开场白吧！", force=True)
        self._ensure_loop()
        return self.get_state()

    async def stop_doudizhu(self) -> Dict[str, Any]:
        await self._stop_loop()
        self.doudizhu.reset()
        self.last_banner = "斗地主已结束重置"
        await self._emit_game()
        return self.get_state()

    async def user_ddz_bid(self, score: int) -> Dict[str, Any]:
        res = self.doudizhu.apply_bid("user", score)
        await self._handle_ddz_post_bid(res)
        self._ensure_loop()
        return self.get_state()

    async def user_ddz_play(self, card_ids: List[str]) -> Dict[str, Any]:
        res = self.doudizhu.apply_play("user", card_ids)
        await self._handle_ddz_post_play(res, spoken_already=False)
        self._ensure_loop()
        return self.get_state()

    async def user_ddz_pass(self) -> Dict[str, Any]:
        self.doudizhu.apply_pass("user")
        self.last_banner = f"{self.name_of('user')} 选择不出"
        await self._emit_game()
        self._ensure_loop()
        return self.get_state()

    def get_user_ddz_hint(self) -> Dict[str, Any]:
        if self.doudizhu.status != "playing" or self.doudizhu.current_player != "user":
            return {"ok": False, "cardIds": [], "label": "还没轮到你出牌"}
        opts = self.doudizhu.rank_candidate_plays("user", top_k=3)
        if not opts:
            return {"ok": False, "cardIds": [], "label": "无可出牌型"}
        best = opts[0]
        return {"ok": True, "action": best["action"], "cardIds": best["cardIds"], "label": best["label"], "reason": best["reason"]}

    async def _handle_ddz_post_bid(self, res: Dict[str, Any]) -> None:
        pname = self.name_of(res["player"])
        score = res["score"]
        if res["highlight"] == "landlord_decided":
            ll = res["landlord"]
            bottom_txt = format_cards_short(self.doudizhu.bottom_cards)
            self.last_banner = f"👑 {self.name_of(ll)} 成为地主（倍率 ×{self.doudizhu.multiplier}）！底牌：{bottom_txt}"
            await self._post_system(self.last_banner)
            speaker = self._pick_banter_speaker([ll] + [p for p in self.doudizhu.players if p != ll])
            if speaker:
                self._schedule_banter(
                    speaker,
                    f"斗地主定下地主啦！{self.name_of(ll)} 拿下地主（底牌：{bottom_txt}，倍率×{self.doudizhu.multiplier}），说一句开打前的调侃吧！",
                    force=True,
                )
        else:
            self.last_banner = f"{pname}：{'不叫' if score == 0 else f'叫 {score} 分！'}"
        await self._emit_game()

    async def _handle_ddz_post_play(self, res: Dict[str, Any], spoken_already: bool) -> None:
        p = res["player"]
        pname = self.name_of(p)
        info = res["info"]
        hl = res["highlight"]
        cards_txt = format_cards_short(res["cards"])

        if hl == "win":
            side_txt = "地主大胜 👑" if self.doudizhu.winner_side == "landlord" else "农民翻盘联胜 🎉"
            self.last_banner = f"🏆 斗地主结束！{pname} 率先出完（{info['label']}），{side_txt}｜最终倍率 ×{self.doudizhu.multiplier}"
            await self._post_system(self.last_banner)
            speaker = self._pick_banter_speaker([p, self.doudizhu.landlord or ""] + self.doudizhu.players)
            if speaker and not spoken_already:
                self._schedule_banter(speaker, f"斗地主结束！{pname} 打出 {info['label']} 获胜，{side_txt}，来一句赛后复盘吧！", force=True)
        elif hl in ("rocket", "bomb"):
            emoji = "🚀" if hl == "rocket" else "💣"
            self.last_banner = f"{emoji} {pname} 甩出【{info['label']}】({cards_txt})！倍率翻倍至 ×{self.doudizhu.multiplier}！"
            await self._post_system(self.last_banner)
            if not spoken_already and self.ai_mode == "hybrid":
                speaker = self._pick_banter_speaker([p] + [x for x in self.doudizhu.players if x != p])
                if speaker:
                    self._schedule_banter(speaker, f"斗地主高能瞬间！{pname} 甩出 {info['label']}，倍率涨到 ×{self.doudizhu.multiplier}！快发一句反应！", force=True)
        elif hl == "plane":
            self.last_banner = f"✈️ {pname} 起飞打出 {info['label']}（{cards_txt}）！"
        elif hl == "low_cards":
            rem = res["remaining"]
            self.last_banner = f"⚡ 警报！{pname} 只剩 {rem} 张牌了！"
            if not spoken_already and self.ai_mode == "hybrid":
                speaker = self._pick_banter_speaker([x for x in self.doudizhu.players if x != p] + [p])
                if speaker:
                    self._schedule_banter(speaker, f"斗地主紧张时刻！{pname} 只剩最后 {rem} 张牌了，快喊一句！")
        else:
            self.last_banner = f"{pname} 出牌：{info['label']}（{cards_txt}）"
        await self._emit_game()

    # Background AI Loop
    async def _ai_driver_loop(self) -> None:
        try:
            while not self.paused:
                if self.active_game == "gomoku" and self.gomoku.status == "playing":
                    cur = self.gomoku.current_player
                    if cur is None or cur == "user":
                        break
                    await self._run_gomoku_ai_turn(cur)
                elif self.active_game == "doudizhu" and self.doudizhu.status in ("bidding", "playing"):
                    cur = self.doudizhu.current_player
                    if cur is None or cur == "user":
                        break
                    if self.doudizhu.status == "bidding":
                        await self._run_ddz_ai_bid(cur)
                    else:
                        await self._run_ddz_ai_play(cur)
                else:
                    break
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            await self._post_system(f"游戏 AI 回合异常：{exc}")
        finally:
            self.ai_thinking = None
            await self._emit_game()

    async def _run_gomoku_ai_turn(self, agent_id: str) -> None:
        if self.ai_mode == "llm_every_turn" and self._is_muted and self._is_muted(agent_id):
            self.paused = True
            self.last_banner = f"💤 {self.name_of(agent_id)} 正在休眠保护中，对局已自动暂停（切「混合快节奏」可继续）"
            await self._post_system(self.last_banner)
            await self._emit_game()
            return

        self.ai_thinking = agent_id
        await self._emit_game()
        cands = self.gomoku.rank_candidate_moves(agent_id, top_k=5, randomize=True)
        if not cands:
            return

        chosen = cands[0]
        spoken = False
        if self.ai_mode == "llm_every_turn":
            display_cands = list(cands)
            if not display_cands[0].get("urgent") and len(display_cands) > 1:
                random.shuffle(display_cands)
            cand_lines = "\n".join(f"{i + 1}. 坐标 {c['coord']} — {c['reason']}" for i, c in enumerate(display_cands))
            idx, say = await self._llm_pick_candidate(agent_id, self.gomoku.format_summary_for_llm(), cand_lines, len(display_cands))
            if self._is_muted and self._is_muted(agent_id):
                self.paused = True
                self.ai_thinking = None
                self.last_banner = f"🛡️ {self.name_of(agent_id)} 已自动休眠保护，棋局停在第 {len(self.gomoku.moves)} 手保留残局"
                await self._emit_game()
                return
            chosen = display_cands[idx - 1]
            if say:
                msg = memory_store.append_message(agent_id, self.name_of(agent_id), say, meta={"game": "gomoku"})
                await self._emit("message", msg)
                spoken = True
        else:
            await asyncio.sleep(0.85)
            chosen = self.gomoku.pick_hybrid_move(agent_id) or cands[0]

        if self.paused or self.gomoku.status != "playing" or self.gomoku.current_player != agent_id:
            return
        self.ai_thinking = None
        res = self.gomoku.apply_move(agent_id, chosen["r"], chosen["c"])
        await self._handle_gomoku_post_move(res, spoken_already=spoken)

    async def _run_ddz_ai_bid(self, agent_id: str) -> None:
        self.ai_thinking = agent_id
        await self._emit_game()
        await asyncio.sleep(0.85)
        if self.paused or self.doudizhu.status != "bidding" or self.doudizhu.current_player != agent_id:
            return
        score = self.doudizhu.choose_bid(agent_id)
        self.ai_thinking = None
        res = self.doudizhu.apply_bid(agent_id, score)
        await self._handle_ddz_post_bid(res)

    async def _run_ddz_ai_play(self, agent_id: str) -> None:
        if self.ai_mode == "llm_every_turn" and self._is_muted and self._is_muted(agent_id):
            self.paused = True
            self.last_banner = f"💤 {self.name_of(agent_id)} 正在休眠保护中，牌局已自动暂停（切「混合快节奏」可继续）"
            await self._post_system(self.last_banner)
            await self._emit_game()
            return

        self.ai_thinking = agent_id
        await self._emit_game()
        opts = self.doudizhu.rank_candidate_plays(agent_id, top_k=5)
        if not opts:
            return

        chosen = opts[0]
        spoken = False
        if self.ai_mode == "llm_every_turn":
            display_opts = list(opts)
            if display_opts[0].get("score", 0) < 9000 and len(display_opts) > 1:
                random.shuffle(display_opts)
            cand_lines = "\n".join(f"{i + 1}. {o['label']} ({o['cardsText']}) — {o['reason']}" for i, o in enumerate(display_opts))
            idx, say = await self._llm_pick_candidate(agent_id, self.doudizhu.format_summary_for_llm(viewer=agent_id), cand_lines, len(display_opts))
            if self._is_muted and self._is_muted(agent_id):
                self.paused = True
                self.ai_thinking = None
                self.last_banner = f"🛡️ {self.name_of(agent_id)} 已自动休眠保护，牌局已暂停"
                await self._emit_game()
                return
            chosen = display_opts[idx - 1]
            if say:
                msg = memory_store.append_message(agent_id, self.name_of(agent_id), say, meta={"game": "doudizhu"})
                await self._emit("message", msg)
                spoken = True
        else:
            await asyncio.sleep(0.95)

        if self.paused or self.doudizhu.status != "playing" or self.doudizhu.current_player != agent_id:
            return
        self.ai_thinking = None
        if chosen["action"] == "pass":
            self.doudizhu.apply_pass(agent_id)
            self.last_banner = f"{self.name_of(agent_id)}：不出"
            await self._emit_game()
        else:
            res = self.doudizhu.apply_play(agent_id, chosen["cardIds"])
            await self._handle_ddz_post_play(res, spoken_already=spoken)
