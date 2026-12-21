"""
Gomoku (15x15) deterministic rule referee + heuristic tactical candidate AI engine.
Dynamically accepts any 2 distinct players from the configured room roster.
"""
from __future__ import annotations

import random
import time
from typing import Any, Dict, List, Optional, Tuple

BOARD_SIZE = 15
COLS = "ABCDEFGHIJKLMNO"
DIRS = ((1, 0), (0, 1), (1, 1), (1, -1))


def coord_label(r: int, c: int) -> str:
    return f"{COLS[c]}{BOARD_SIZE - r}"


def _in_bounds(r: int, c: int) -> bool:
    return 0 <= r < BOARD_SIZE and 0 <= c < BOARD_SIZE


def _evaluate_line_at(board: List[List[int]], r: int, c: int, dr: int, dc: int, color: int) -> Tuple[int, int]:
    cnt = 1
    open_ends = 0

    nr, nc = r + dr, c + dc
    while _in_bounds(nr, nc) and board[nr][nc] == color:
        cnt += 1
        nr += dr
        nc += dc
    if _in_bounds(nr, nc) and board[nr][nc] == 0:
        open_ends += 1

    nr, nc = r - dr, c - dc
    while _in_bounds(nr, nc) and board[nr][nc] == color:
        cnt += 1
        nr -= dr
        nc -= dc
    if _in_bounds(nr, nc) and board[nr][nc] == 0:
        open_ends += 1

    return cnt, open_ends


def _pattern_score(cnt: int, open_ends: int) -> Tuple[int, str]:
    if cnt >= 5:
        return 100000, "五连"
    if cnt == 4:
        if open_ends == 2:
            return 16000, "活四"
        if open_ends == 1:
            return 3400, "冲四"
        return 0, ""
    if cnt == 3:
        if open_ends == 2:
            return 1350, "活三"
        if open_ends == 1:
            return 240, "眠三"
        return 0, ""
    if cnt == 2:
        if open_ends == 2:
            return 190, "活二"
        if open_ends == 1:
            return 35, "眠二"
        return 0, ""
    return 8, ""


def _score_point_for(board: List[List[int]], r: int, c: int, color: int) -> Tuple[int, List[str]]:
    total = 0
    tags: List[str] = []
    live_three = 0
    rush_four = 0
    for dr, dc in DIRS:
        cnt, open_ends = _evaluate_line_at(board, r, c, dr, dc, color)
        sc, tag = _pattern_score(cnt, open_ends)
        total += sc
        if tag:
            tags.append(tag)
        if tag == "活三":
            live_three += 1
        elif tag == "冲四":
            rush_four += 1
    if rush_four >= 2:
        total += 12000
        tags.append("双冲四")
    elif rush_four >= 1 and live_three >= 1:
        total += 11000
        tags.append("冲四活三")
    elif live_three >= 2:
        total += 4500
        tags.append("双活三")
    return total, tags


class GomokuGame:
    def __init__(self, valid_players: List[str], player_names: Dict[str, str]) -> None:
        self.valid_players = list(valid_players)
        self.player_names = dict(player_names)
        self.status: str = "idle"
        self.black: str = self.valid_players[0]
        self.white: str = self.valid_players[1] if len(self.valid_players) > 1 else self.valid_players[0]
        self.board: List[List[int]] = [[0] * BOARD_SIZE for _ in range(BOARD_SIZE)]
        self.turn_color: int = 1
        self.moves: List[Dict[str, Any]] = []
        self.winner: Optional[str] = None
        self.win_line: List[List[int]] = []
        self.started_at: float = 0.0
        self.round_id: int = 0

    def name_of(self, player_id: str) -> str:
        return self.player_names.get(player_id, player_id)

    def start(self, black: str, white: str) -> Dict[str, Any]:
        if black not in self.valid_players or white not in self.valid_players:
            raise ValueError("Selected player is not in room roster")
        if black == white:
            raise ValueError("黑方和白方不能选同一个人")
        self.round_id += 1
        self.status = "playing"
        self.black = black
        self.white = white
        self.board = [[0] * BOARD_SIZE for _ in range(BOARD_SIZE)]
        self.turn_color = 1
        self.moves = []
        self.winner = None
        self.win_line = []
        self.started_at = time.time()
        return self.to_dict()

    def reset(self) -> Dict[str, Any]:
        self.status = "idle"
        self.board = [[0] * BOARD_SIZE for _ in range(BOARD_SIZE)]
        self.turn_color = 1
        self.moves = []
        self.winner = None
        self.win_line = []
        return self.to_dict()

    @property
    def current_player(self) -> Optional[str]:
        if self.status != "playing":
            return None
        return self.black if self.turn_color == 1 else self.white

    def color_of(self, player: str) -> int:
        if player == self.black:
            return 1
        if player == self.white:
            return 2
        return 0

    def _check_win(self, r: int, c: int, color: int) -> List[List[int]]:
        for dr, dc in DIRS:
            pts = [[r, c]]
            nr, nc = r + dr, c + dc
            while _in_bounds(nr, nc) and self.board[nr][nc] == color:
                pts.append([nr, nc])
                nr += dr
                nc += dc
            nr, nc = r - dr, c - dc
            while _in_bounds(nr, nc) and self.board[nr][nc] == color:
                pts.insert(0, [nr, nc])
                nr -= dr
                nc -= dc
            if len(pts) >= 5:
                return pts
        return []

    def apply_move(self, player: str, r: int, c: int) -> Dict[str, Any]:
        if self.status != "playing":
            raise ValueError("当前没有进行中的五子棋对局")
        if player != self.current_player:
            raise ValueError(f"还没轮到 {self.name_of(player)} 落子")
        if not _in_bounds(r, c):
            raise ValueError("落子坐标越界")
        if self.board[r][c] != 0:
            raise ValueError(f"位置 {coord_label(r, c)} 已经有棋子了")

        color = self.turn_color
        opp_color = 2 if color == 1 else 1
        atk_score, atk_tags = _score_point_for(self.board, r, c, color)
        def_score, def_tags = _score_point_for(self.board, r, c, opp_color)

        self.board[r][c] = color
        move_entry = {
            "step": len(self.moves) + 1,
            "player": player,
            "playerName": self.name_of(player),
            "color": color,
            "r": r,
            "c": c,
            "coord": coord_label(r, c),
        }
        self.moves.append(move_entry)

        highlight_tag = ""
        win_pts = self._check_win(r, c, color)
        if win_pts:
            self.status = "finished"
            self.winner = player
            self.win_line = win_pts
            highlight_tag = "win"
        elif len(self.moves) >= BOARD_SIZE * BOARD_SIZE:
            self.status = "finished"
            self.winner = "draw"
            highlight_tag = "draw"
        else:
            self.turn_color = opp_color
            if atk_score >= 11000 or "活四" in atk_tags or "双活三" in atk_tags:
                highlight_tag = "lethal_threat"
            elif def_score >= 15000:
                highlight_tag = "critical_block"
            elif len(self.moves) in (1, 2):
                highlight_tag = "opening"

        return {
            "move": move_entry,
            "highlight": highlight_tag,
            "atkTags": atk_tags,
            "defTags": def_tags,
            "state": self.to_dict(),
        }

    def rank_candidate_moves(self, player: str, top_k: int = 5, randomize: bool = True) -> List[Dict[str, Any]]:
        if self.status != "playing":
            return []
        color = self.color_of(player)
        if color == 0:
            return []
        opp_color = 2 if color == 1 else 1

        if not self.moves:
            openings = [
                (7, 7, "天元居中占势"),
                (7, 8, "偏右先手布阵"),
                (6, 7, "偏上先手布阵"),
                (6, 8, "星位斜开外势"),
                (8, 6, "左下灵动起手"),
            ]
            if randomize:
                first = openings[0]
                rest = openings[1:]
                random.shuffle(rest)
                openings = ([first] + rest) if random.random() < 0.55 else (rest + [first])
            return [
                {"r": r, "c": c, "coord": coord_label(r, c), "score": 1000 - i, "reason": desc, "urgent": False}
                for i, (r, c, desc) in enumerate(openings[: max(1, top_k)])
            ]

        if len(self.moves) == 1:
            r0, c0 = self.moves[0]["r"], self.moves[0]["c"]
            patterns = [
                (-1, -1, "斜指贴身（灵动对攻）"),
                (-1, 1, "斜指展开（外势对攻）"),
                (1, -1, "左下斜指（灵活变阵）"),
                (1, 1, "右下斜指（斜向抢势）"),
                (-1, 0, "直指紧逼（正面硬碰）"),
                (1, 0, "下方直指（稳守反击）"),
                (0, -1, "左侧直指（紧凑贴身）"),
                (0, 1, "右侧直指（积极扩张）"),
                (-1, 2, "桂马挂角（轻灵外势）"),
                (2, -1, "大斜挂角（出奇制胜）"),
            ]
            valid_ops = [
                (r0 + dr, c0 + dc, desc)
                for dr, dc, desc in patterns
                if _in_bounds(r0 + dr, c0 + dc) and self.board[r0 + dr][c0 + dc] == 0
            ]
            if randomize:
                random.shuffle(valid_ops)
            return [
                {"r": r, "c": c, "coord": coord_label(r, c), "score": 900 - i, "reason": desc, "urgent": False}
                for i, (r, c, desc) in enumerate(valid_ops[: max(1, top_k)])
            ]

        candidates_set = set()
        for r in range(BOARD_SIZE):
            for c in range(BOARD_SIZE):
                if self.board[r][c] != 0:
                    for dr in range(-2, 3):
                        for dc in range(-2, 3):
                            nr, nc = r + dr, c + dc
                            if _in_bounds(nr, nc) and self.board[nr][nc] == 0:
                                candidates_set.add((nr, nc))

        scored: List[Dict[str, Any]] = []
        for r, c in candidates_set:
            atk, atk_tags = _score_point_for(self.board, r, c, color)
            dfn, def_tags = _score_point_for(self.board, r, c, opp_color)
            urgent = False
            if atk >= 100000:
                total = 1_000_000
                reason = "绝杀五连"
                urgent = True
            elif dfn >= 100000:
                total = 900_000
                reason = "紧急堵死对手五连"
                urgent = True
            elif atk >= 16000:
                total = 500_000 + atk
                reason = "进攻成活四"
                urgent = True
            elif dfn >= 16000:
                total = 420_000 + dfn
                reason = "封堵对手活四"
                urgent = True
            else:
                center_bias = max(0, 14 - (abs(r - 7) + abs(c - 7))) * 2
                base = atk * 1.05 + dfn * 1.00 + center_bias
                noise = random.uniform(0.88, 1.14) if randomize else 1.0
                total = int(base * noise + (random.uniform(0, 18.0) if randomize else 0.0))
                if atk_tags and def_tags:
                    reason = f"攻守兼备（己{'/'.join(atk_tags[:1])} · 防{'/'.join(def_tags[:1])}）"
                elif atk_tags and atk >= dfn:
                    reason = f"主动进攻（{'/'.join(atk_tags[:2])}）"
                elif def_tags:
                    reason = f"稳健防守（防对手{'/'.join(def_tags[:2])}）"
                else:
                    reason = "外势扩张"
            scored.append({"r": r, "c": c, "coord": coord_label(r, c), "score": total, "atk": atk, "dfn": dfn, "reason": reason, "urgent": urgent})

        scored.sort(key=lambda x: x["score"], reverse=True)
        if scored and scored[0]["urgent"]:
            urgent_only = [m for m in scored if m["urgent"]]
            return urgent_only[: max(1, min(top_k, len(urgent_only)))]

        picked: List[Dict[str, Any]] = []
        seen_rc = set()

        def _add(m: Dict[str, Any]) -> None:
            key = (m["r"], m["c"])
            if key not in seen_rc and len(picked) < max(1, top_k):
                seen_rc.add(key)
                picked.append(m)

        for m in scored[:2]:
            _add(m)
        best_atk = max(scored[:12], key=lambda x: x["atk"], default=None)
        if best_atk:
            _add(best_atk)
        best_dfn = max(scored[:12], key=lambda x: x["dfn"], default=None)
        if best_dfn:
            _add(best_dfn)
        for m in scored:
            _add(m)
            if len(picked) >= max(1, top_k):
                break
        return picked

    def pick_hybrid_move(self, player: str) -> Optional[Dict[str, Any]]:
        cands = self.rank_candidate_moves(player, top_k=5, randomize=True)
        if not cands:
            return None
        if cands[0].get("urgent") or len(cands) == 1:
            return cands[0]
        top_sc = max(1, cands[0]["score"])
        near = [c for c in cands[:3] if c["score"] >= top_sc * 0.85]
        return random.choices(near, weights=[max(1, c["score"]) for c in near], k=1)[0]

    def format_summary_for_llm(self) -> str:
        recent = self.moves[-8:]
        seq = " -> ".join(f"{m['step']}.{m['playerName']}({m['coord']})" for m in recent if m.get("coord")) or "刚开局"
        return (
            f"五子棋（15×15）｜黑方：{self.name_of(self.black)} vs 白方：{self.name_of(self.white)}｜"
            f"已走 {len(self.moves)} 手｜最近落子：{seq}"
        )

    def restore_from_dict(self, data: Dict[str, Any]) -> bool:
        try:
            board = data.get("board")
            if not isinstance(board, list) or len(board) != BOARD_SIZE:
                return False
            black = str(data.get("black", ""))
            white = str(data.get("white", ""))
            if black not in self.valid_players or white not in self.valid_players:
                return False
            self.round_id = int(data.get("roundId", 1) or 1)
            self.status = str(data.get("status", "idle"))
            self.black = black
            self.white = white
            self.turn_color = int(data.get("turnColor", 1) or 1)
            self.board = [[int(cell) for cell in row] for row in board]
            recent = data.get("recentMoves") or []
            last_mv = data.get("lastMove")
            move_count = int(data.get("moveCount", 0) or 0)
            self.moves = list(recent)
            if move_count > len(self.moves):
                pad_n = move_count - len(self.moves)
                self.moves = (
                    [{"step": i + 1, "player": "", "playerName": "", "color": 0, "r": -1, "c": -1, "coord": ""} for i in range(pad_n)]
                    + self.moves
                )
            elif not self.moves and last_mv:
                self.moves = [last_mv]
            self.winner = data.get("winner")
            self.win_line = list(data.get("winLine") or [])
            return True
        except Exception:
            return False

    def to_dict(self) -> Dict[str, Any]:
        last_move = self.moves[-1] if self.moves else None
        return {
            "roundId": self.round_id,
            "status": self.status,
            "black": self.black,
            "blackName": self.name_of(self.black),
            "white": self.white,
            "whiteName": self.name_of(self.white),
            "turnColor": self.turn_color,
            "currentPlayer": self.current_player,
            "currentPlayerName": self.name_of(self.current_player) if self.current_player else "",
            "board": self.board,
            "moveCount": len(self.moves),
            "lastMove": last_move,
            "recentMoves": self.moves[-12:],
            "winner": self.winner,
            "winnerName": "平局" if self.winner == "draw" else (self.name_of(self.winner) if self.winner else ""),
            "winLine": self.win_line,
        }
