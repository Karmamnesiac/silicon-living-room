"""
Doudizhu (Fight the Landlord) 54-card deterministic rule referee + tactical candidate AI engine.
Supports any 3 distinct players from the configured room roster and all 14 standard hand types.
"""
from __future__ import annotations

import random
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple

SUITS = ("♠", "♥", "♣", "♦")
RANK_LABELS = {
    3: "3",
    4: "4",
    5: "5",
    6: "6",
    7: "7",
    8: "8",
    9: "9",
    10: "10",
    11: "J",
    12: "Q",
    13: "K",
    14: "A",
    15: "2",
    16: "小王",
    17: "大王",
}


def make_deck() -> List[Dict[str, Any]]:
    deck: List[Dict[str, Any]] = []
    cid = 1
    for rank in range(3, 16):
        for suit in SUITS:
            deck.append(
                {
                    "id": f"c{cid}",
                    "rank": rank,
                    "label": RANK_LABELS[rank],
                    "suit": suit,
                    "red": suit in ("♥", "♦"),
                }
            )
            cid += 1
    deck.append({"id": f"c{cid}", "rank": 16, "label": "小王", "suit": "🃏", "red": False})
    deck.append({"id": f"c{cid + 1}", "rank": 17, "label": "大王", "suit": "👑", "red": True})
    return deck


def sort_cards(cards: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    suit_ord = {"♠": 0, "♥": 1, "♣": 2, "♦": 3, "🃏": 4, "👑": 5}
    return sorted(cards, key=lambda c: (-c["rank"], suit_ord.get(c["suit"], 9), c["id"]))


def format_cards_short(cards: List[Dict[str, Any]]) -> str:
    if not cards:
        return "不出"
    ordered = sorted(cards, key=lambda c: c["rank"])
    return " ".join(c["label"] for c in ordered)


def _is_consecutive(ranks: List[int]) -> bool:
    if not ranks or max(ranks) >= 15:
        return False
    return all(ranks[i] + 1 == ranks[i + 1] for i in range(len(ranks) - 1))


def analyze_hand(cards: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    n = len(cards)
    if n == 0:
        return None
    ranks = sorted(c["rank"] for c in cards)
    cnt = Counter(ranks)
    freq = sorted(cnt.items(), key=lambda kv: (-kv[1], -kv[0]))
    counts_only = sorted(cnt.values(), reverse=True)

    if n == 1:
        r = ranks[0]
        return {"type": "single", "label": f"单张 {RANK_LABELS[r]}", "mainRank": r, "length": 1, "count": 1}

    if n == 2:
        if ranks == [16, 17]:
            return {"type": "rocket", "label": "王炸！", "mainRank": 17, "length": 1, "count": 2}
        if counts_only == [2]:
            r = ranks[0]
            return {"type": "pair", "label": f"对 {RANK_LABELS[r]}", "mainRank": r, "length": 1, "count": 2}
        return None

    if n == 3 and counts_only == [3]:
        r = ranks[0]
        return {"type": "triple", "label": f"三个 {RANK_LABELS[r]}", "mainRank": r, "length": 1, "count": 3}

    if n == 4:
        if counts_only == [4]:
            r = ranks[0]
            return {"type": "bomb", "label": f"炸弹 {RANK_LABELS[r]}！", "mainRank": r, "length": 1, "count": 4}
        if counts_only == [3, 1]:
            r = freq[0][0]
            return {"type": "triple_one", "label": f"三带一 ({RANK_LABELS[r]})", "mainRank": r, "length": 1, "count": 4}
        return None

    if n == 5 and counts_only == [3, 2]:
        r = freq[0][0]
        return {"type": "triple_two", "label": f"三带二 ({RANK_LABELS[r]})", "mainRank": r, "length": 1, "count": 5}

    if n >= 5 and len(cnt) == n and _is_consecutive(ranks):
        return {
            "type": "straight",
            "label": f"顺子 ({RANK_LABELS[ranks[0]]}~{RANK_LABELS[ranks[-1]]})",
            "mainRank": ranks[-1],
            "length": n,
            "count": n,
        }

    if n >= 6 and n % 2 == 0 and all(v == 2 for v in cnt.values()):
        uniq = sorted(cnt.keys())
        if _is_consecutive(uniq):
            return {
                "type": "pair_straight",
                "label": f"连对 ({RANK_LABELS[uniq[0]]}~{RANK_LABELS[uniq[-1]]})",
                "mainRank": uniq[-1],
                "length": len(uniq),
                "count": n,
            }

    if n == 6 and 4 in cnt.values():
        four_ranks = [r for r, v in cnt.items() if v == 4]
        if len(four_ranks) == 1:
            r = four_ranks[0]
            return {"type": "four_two_single", "label": f"四带二 ({RANK_LABELS[r]})", "mainRank": r, "length": 1, "count": 6}
    if n == 8 and counts_only == [4, 2, 2]:
        r = [rk for rk, v in cnt.items() if v == 4][0]
        return {"type": "four_two_pair", "label": f"四带两对 ({RANK_LABELS[r]})", "mainRank": r, "length": 1, "count": 8}

    triple_candidates = sorted(r for r, v in cnt.items() if v >= 3 and r < 15)
    if len(triple_candidates) >= 2:
        for k in range(len(triple_candidates), 1, -1):
            for start_i in range(len(triple_candidates) - k + 1):
                seq = triple_candidates[start_i : start_i + k]
                if not _is_consecutive(seq):
                    continue
                rem = Counter(cnt)
                for sr in seq:
                    rem[sr] -= 3
                    if rem[sr] == 0:
                        del rem[sr]
                rem_cards = sum(rem.values())
                if rem_cards == 0 and n == 3 * k:
                    return {
                        "type": "plane",
                        "label": f"飞机 ({RANK_LABELS[seq[0]]}~{RANK_LABELS[seq[-1]]})",
                        "mainRank": seq[-1],
                        "length": k,
                        "count": n,
                    }
                if rem_cards == k and n == 4 * k:
                    return {
                        "type": "plane_single",
                        "label": f"飞机带单 ({RANK_LABELS[seq[0]]}~{RANK_LABELS[seq[-1]]})",
                        "mainRank": seq[-1],
                        "length": k,
                        "count": n,
                    }
                if rem_cards == 2 * k and n == 5 * k and all(v in (2, 4) for v in rem.values()):
                    return {
                        "type": "plane_pair",
                        "label": f"飞机带对 ({RANK_LABELS[seq[0]]}~{RANK_LABELS[seq[-1]]})",
                        "mainRank": seq[-1],
                        "length": k,
                        "count": n,
                    }

    return None


def can_beat(play_info: Dict[str, Any], target_info: Optional[Dict[str, Any]]) -> bool:
    if target_info is None:
        return True
    pt, tt = play_info["type"], target_info["type"]
    if pt == "rocket":
        return True
    if tt == "rocket":
        return False
    if pt == "bomb" and tt != "bomb":
        return True
    if pt != tt:
        return False
    if play_info["length"] != target_info["length"] or play_info["count"] != target_info["count"]:
        return False
    return play_info["mainRank"] > target_info["mainRank"]


def _group_by_rank(hand: List[Dict[str, Any]]) -> Dict[int, List[Dict[str, Any]]]:
    groups: Dict[int, List[Dict[str, Any]]] = {}
    for c in sort_cards(hand):
        groups.setdefault(c["rank"], []).append(c)
    return groups


def _enumerate_all_plays(hand: List[Dict[str, Any]], target: Optional[Dict[str, Any]] = None) -> List[Tuple[List[Dict[str, Any]], Dict[str, Any]]]:
    groups = _group_by_rank(hand)
    ranks_asc = sorted(groups.keys())
    results: List[Tuple[List[Dict[str, Any]], Dict[str, Any]]] = []
    seen_keys = set()

    def add_cards(cards: List[Dict[str, Any]]) -> None:
        info = analyze_hand(cards)
        if not info:
            return
        if target is not None and not can_beat(info, target):
            return
        key = (info["type"], tuple(sorted(c["rank"] for c in cards)))
        if key in seen_keys:
            return
        seen_keys.add(key)
        results.append((sort_cards(cards), info))

    want_type = target["type"] if target else None
    want_len = target["length"] if target else None

    if 16 in groups and 17 in groups:
        add_cards([groups[16][0], groups[17][0]])
    for r in ranks_asc:
        if len(groups[r]) == 4:
            add_cards(groups[r][:4])

    if want_type in (None, "single"):
        for r in ranks_asc:
            add_cards(groups[r][:1])

    if want_type in (None, "pair"):
        for r in ranks_asc:
            if len(groups[r]) >= 2:
                add_cards(groups[r][:2])

    if want_type in (None, "triple", "triple_one", "triple_two"):
        for r in ranks_asc:
            if len(groups[r]) >= 3:
                base = groups[r][:3]
                if want_type in (None, "triple"):
                    add_cards(base)
                if want_type in (None, "triple_one"):
                    kickers = sorted([kr for kr in ranks_asc if kr != r], key=lambda kr: (len(groups[kr]) >= 4, len(groups[kr]), kr))[:3]
                    for kr in kickers:
                        add_cards(base + groups[kr][:1])
                if want_type in (None, "triple_two"):
                    pair_kickers = sorted(
                        [kr for kr in ranks_asc if kr != r and len(groups[kr]) >= 2],
                        key=lambda kr: (len(groups[kr]) >= 4, len(groups[kr]), kr),
                    )[:3]
                    for kr in pair_kickers:
                        add_cards(base + groups[kr][:2])

    if want_type in (None, "straight"):
        valid_r = [r for r in ranks_asc if r < 15]
        i = 0
        while i < len(valid_r):
            j = i
            while j + 1 < len(valid_r) and valid_r[j + 1] == valid_r[j] + 1:
                j += 1
            run = valid_r[i : j + 1]
            if len(run) >= 5:
                lengths = [want_len] if want_len else range(5, len(run) + 1)
                for L in lengths:
                    if L is None or L > len(run):
                        continue
                    for s in range(len(run) - L + 1):
                        sub = run[s : s + L]
                        add_cards([groups[rk][0] for rk in sub])
            i = j + 1

    if want_type in (None, "pair_straight"):
        pair_r = [r for r in ranks_asc if r < 15 and len(groups[r]) >= 2]
        i = 0
        while i < len(pair_r):
            j = i
            while j + 1 < len(pair_r) and pair_r[j + 1] == pair_r[j] + 1:
                j += 1
            run = pair_r[i : j + 1]
            if len(run) >= 3:
                lengths = [want_len] if want_len else range(3, len(run) + 1)
                for L in lengths:
                    if L is None or L > len(run):
                        continue
                    for s in range(len(run) - L + 1):
                        sub = run[s : s + L]
                        cards = []
                        for rk in sub:
                            cards.extend(groups[rk][:2])
                        add_cards(cards)
            i = j + 1

    if want_type in (None, "plane", "plane_single", "plane_pair"):
        tri_r = [r for r in ranks_asc if r < 15 and len(groups[r]) >= 3]
        i = 0
        while i < len(tri_r):
            j = i
            while j + 1 < len(tri_r) and tri_r[j + 1] == tri_r[j] + 1:
                j += 1
            run = tri_r[i : j + 1]
            if len(run) >= 2:
                lengths = [want_len] if want_len else range(2, len(run) + 1)
                for L in lengths:
                    if L is None or L > len(run):
                        continue
                    for s in range(len(run) - L + 1):
                        sub = run[s : s + L]
                        base = []
                        for rk in sub:
                            base.extend(groups[rk][:3])
                        if want_type in (None, "plane"):
                            add_cards(base)
                        if want_type in (None, "plane_single"):
                            rem_singles = [c for rk in ranks_asc if rk not in sub for c in groups[rk][:1]]
                            if len(rem_singles) >= L:
                                add_cards(base + rem_singles[:L])
                        if want_type in (None, "plane_pair"):
                            rem_pairs = [groups[rk][:2] for rk in ranks_asc if rk not in sub and len(groups[rk]) >= 2]
                            if len(rem_pairs) >= L:
                                add_cards(base + [c for p in rem_pairs[:L] for c in p])
            i = j + 1

    if want_type in ("four_two_single", "four_two_pair"):
        for r in ranks_asc:
            if len(groups[r]) == 4:
                base = groups[r][:4]
                if want_type == "four_two_single":
                    rem = [c for rk in ranks_asc if rk != r for c in groups[rk][:1]]
                    if len(rem) >= 2:
                        add_cards(base + rem[:2])
                else:
                    rem_p = [groups[rk][:2] for rk in ranks_asc if rk != r and len(groups[rk]) >= 2]
                    if len(rem_p) >= 2:
                        add_cards(base + rem_p[0] + rem_p[1])

    return results


class DoudizhuGame:
    def __init__(self, valid_players: List[str], player_names: Dict[str, str]) -> None:
        self.valid_players = list(valid_players)
        self.player_names = dict(player_names)
        self.status: str = "idle"
        self.players: List[str] = self.valid_players[:3]
        self.hands: Dict[str, List[Dict[str, Any]]] = {}
        self.bottom_cards: List[Dict[str, Any]] = []
        self.landlord: Optional[str] = None
        self.highest_bid: int = 0
        self.highest_bidder: Optional[str] = None
        self.bids: Dict[str, Optional[int]] = {}
        self.bid_order: List[str] = []
        self.current_idx: int = 0
        self.last_play: Optional[Dict[str, Any]] = None
        self.table_plays: Dict[str, Dict[str, Any]] = {}
        self.pass_streak: int = 0
        self.multiplier: int = 1
        self.bomb_count: int = 0
        self.winner_side: Optional[str] = None
        self.winner_player: Optional[str] = None
        self.reveal_all: bool = False
        self.round_id: int = 0
        self.history: List[Dict[str, Any]] = []

    def name_of(self, player_id: str) -> str:
        return self.player_names.get(player_id, player_id)

    def start(self, players: List[str], reveal_all: Optional[bool] = None) -> Dict[str, Any]:
        clean = list(dict.fromkeys(players))
        if len(clean) != 3 or any(p not in self.valid_players for p in clean):
            raise ValueError("斗地主需要选择 3 位不同的参赛成员")
        self.round_id += 1
        if "user" in clean:
            others = [p for p in clean if p != "user"]
            self.players = ["user", others[0], others[1]]
        else:
            self.players = clean

        self.reveal_all = ("user" not in self.players) if reveal_all is None else bool(reveal_all)

        deck = make_deck()
        random.shuffle(deck)
        self.hands = {
            self.players[0]: sort_cards(deck[0:17]),
            self.players[1]: sort_cards(deck[17:34]),
            self.players[2]: sort_cards(deck[34:51]),
        }
        self.bottom_cards = sort_cards(deck[51:54])
        self.landlord = None
        self.highest_bid = 0
        self.highest_bidder = None
        self.bids = {p: None for p in self.players}
        start_idx = random.randint(0, 2)
        self.bid_order = [self.players[(start_idx + i) % 3] for i in range(3)]
        self.current_idx = self.players.index(self.bid_order[0])
        self.status = "bidding"
        self.last_play = None
        self.table_plays = {}
        self.pass_streak = 0
        self.multiplier = 1
        self.bomb_count = 0
        self.winner_side = None
        self.winner_player = None
        self.history = []
        return self.to_dict()

    def reset(self) -> Dict[str, Any]:
        self.status = "idle"
        self.hands = {}
        self.bottom_cards = []
        self.landlord = None
        self.last_play = None
        self.table_plays = {}
        self.winner_side = None
        self.winner_player = None
        self.history = []
        return self.to_dict()

    @property
    def current_player(self) -> Optional[str]:
        if self.status not in ("bidding", "playing"):
            return None
        return self.players[self.current_idx]

    def _finalize_landlord(self, landlord: str, bid_score: int) -> None:
        self.landlord = landlord
        self.multiplier = max(1, bid_score)
        self.hands[landlord] = sort_cards(self.hands[landlord] + self.bottom_cards)
        self.current_idx = self.players.index(landlord)
        self.status = "playing"
        self.table_plays = {}
        self.last_play = None
        self.pass_streak = 0

    def apply_bid(self, player: str, score: int) -> Dict[str, Any]:
        if self.status != "bidding":
            raise ValueError("当前不在叫地主阶段")
        if player != self.current_player:
            raise ValueError(f"还没轮到 {self.name_of(player)} 叫分")
        if score not in (0, 1, 2, 3):
            raise ValueError("叫分只能是 0（不叫）、1、2 或 3 分")
        if score > 0 and score <= self.highest_bid:
            raise ValueError(f"当前最高已叫 {self.highest_bid} 分，只能不叫或叫更高的分")

        self.bids[player] = score
        self.table_plays[player] = {"action": "bid", "text": "不叫" if score == 0 else f"叫 {score} 分！", "cards": []}
        self.history.append({"type": "bid", "player": player, "score": score})

        highlight = ""
        if score == 3:
            self.highest_bid = 3
            self.highest_bidder = player
            self._finalize_landlord(player, 3)
            highlight = "landlord_decided"
        else:
            if score > self.highest_bid:
                self.highest_bid = score
                self.highest_bidder = player
            if all(v is not None for v in self.bids.values()):
                if self.highest_bidder:
                    self._finalize_landlord(self.highest_bidder, self.highest_bid)
                else:
                    self._finalize_landlord(self.bid_order[0], 1)
                highlight = "landlord_decided"
            else:
                next_bidder = next(p for p in self.bid_order if self.bids[p] is None)
                self.current_idx = self.players.index(next_bidder)

        return {"player": player, "score": score, "highlight": highlight, "landlord": self.landlord, "state": self.to_dict()}

    def apply_play(self, player: str, card_ids: List[str]) -> Dict[str, Any]:
        if self.status != "playing":
            raise ValueError("当前不在出牌阶段")
        if player != self.current_player:
            raise ValueError(f"还没轮到 {self.name_of(player)} 出牌")
        if not card_ids:
            raise ValueError("请选择要出的牌")

        hand = self.hands.get(player, [])
        id_map = {c["id"]: c for c in hand}
        if len(set(card_ids)) != len(card_ids) or any(cid not in id_map for cid in card_ids):
            raise ValueError("选中的牌不在手牌中")

        chosen = sort_cards([id_map[cid] for cid in card_ids])
        info = analyze_hand(chosen)
        if not info:
            raise ValueError(f"「{format_cards_short(chosen)}」不是合法的斗地主牌型")

        target_info = None if (self.last_play is None or self.last_play["player"] == player) else self.last_play["info"]
        if not can_beat(info, target_info):
            raise ValueError(f"「{info['label']}」管不住桌上的牌")

        rm = set(card_ids)
        self.hands[player] = [c for c in hand if c["id"] not in rm]
        if target_info is None:
            self.table_plays = {}

        self.last_play = {"player": player, "cards": chosen, "info": info}
        self.table_plays[player] = {"action": "play", "text": info["label"], "cards": chosen}
        self.pass_streak = 0

        if info["type"] in ("bomb", "rocket"):
            self.bomb_count += 1
            self.multiplier *= 2

        self.history.append({"type": "play", "player": player, "label": info["label"], "cardsText": format_cards_short(chosen)})

        highlight = ""
        if len(self.hands[player]) == 0:
            self.status = "finished"
            self.winner_player = player
            self.winner_side = "landlord" if player == self.landlord else "farmers"
            self.reveal_all = True
            highlight = "win"
        else:
            if info["type"] == "rocket":
                highlight = "rocket"
            elif info["type"] == "bomb":
                highlight = "bomb"
            elif info["type"] in ("plane", "plane_single", "plane_pair"):
                highlight = "plane"
            elif len(self.hands[player]) in (1, 2):
                highlight = "low_cards"
            self.current_idx = (self.current_idx + 1) % 3

        return {"player": player, "cards": chosen, "info": info, "highlight": highlight, "remaining": len(self.hands[player]), "state": self.to_dict()}

    def apply_pass(self, player: str) -> Dict[str, Any]:
        if self.status != "playing":
            raise ValueError("当前不在出牌阶段")
        if player != self.current_player:
            raise ValueError(f"还没轮到 {self.name_of(player)}")
        if self.last_play is None or self.last_play["player"] == player:
            raise ValueError("你是本轮领出方，必须出牌不能过")

        self.table_plays[player] = {"action": "pass", "text": "不出", "cards": []}
        self.pass_streak += 1
        self.history.append({"type": "pass", "player": player})

        if self.pass_streak >= 2:
            self.current_idx = self.players.index(self.last_play["player"])
            self.last_play = None
            self.pass_streak = 0
        else:
            self.current_idx = (self.current_idx + 1) % 3

        return {"player": player, "action": "pass", "highlight": "", "state": self.to_dict()}

    def choose_bid(self, player: str) -> int:
        hand = self.hands.get(player, [])
        cnt = Counter(c["rank"] for c in hand)
        strength = 0.0
        if cnt[17]:
            strength += 4
        if cnt[16]:
            strength += 3
        strength += cnt[15] * 2
        strength += cnt[14] * 0.7
        strength += sum(1 for r, v in cnt.items() if v == 4) * 5
        if cnt[16] and cnt[17]:
            strength += 4
        want = 3 if strength >= 11.5 else (2 if strength >= 8.0 else (1 if strength >= 5.2 else 0))
        return 0 if want <= self.highest_bid else want

    def rank_candidate_plays(self, player: str, top_k: int = 5) -> List[Dict[str, Any]]:
        if self.status != "playing":
            return []
        hand = self.hands.get(player, [])
        is_free_lead = self.last_play is None or self.last_play["player"] == player
        target_info = None if is_free_lead else self.last_play["info"]
        all_plays = _enumerate_all_plays(hand, target_info)

        last_owner = self.last_play["player"] if (self.last_play and not is_free_lead) else None
        is_teammate_lead = (
            last_owner is not None and self.landlord is not None and player != self.landlord and last_owner != self.landlord
        )
        opponent_low = any(
            len(self.hands[p]) <= 2 for p in self.players if p != player and (player == self.landlord or p == self.landlord)
        )
        rank_counts = Counter(c["rank"] for c in hand)
        options: List[Dict[str, Any]] = []

        for cards, info in all_plays:
            rem_len = len(hand) - len(cards)
            pt = info["type"]
            mr = info["mainRank"]
            score = 0.0
            reason = info["label"]
            if rem_len == 0:
                score = 10000.0
                reason = f"直接走完获胜（{info['label']}）"
            elif is_free_lead:
                if pt in ("rocket", "bomb"):
                    score = -250.0 if rem_len > 3 else 500.0
                elif pt in ("plane", "plane_single", "plane_pair"):
                    score = 420.0 + len(cards) * 18 - mr * 4
                elif pt in ("straight", "pair_straight"):
                    score = 380.0 + len(cards) * 16 - mr * 5
                elif pt in ("triple_one", "triple_two", "triple"):
                    score = 310.0 + len(cards) * 12 - mr * 7
                elif pt == "pair":
                    score = 220.0 - mr * 9
                else:
                    score = (190.0 + mr * 6) if opponent_low else (180.0 - mr * 10)
            else:
                if pt in ("rocket", "bomb"):
                    score = -600.0 if is_teammate_lead else ((480.0 - mr * 3) if (opponent_low or len(hand) <= 6) else -80.0)
                else:
                    score = 260.0 - mr * 12 + len(cards) * 6
                    if is_teammate_lead and target_info and target_info["mainRank"] >= 12:
                        score -= 240.0

            if pt not in ("bomb", "rocket") and any(rank_counts[c["rank"]] == 4 for c in cards):
                score -= 220.0

            options.append(
                {
                    "action": "play",
                    "cardIds": [c["id"] for c in cards],
                    "cardsText": format_cards_short(cards),
                    "label": info["label"],
                    "type": pt,
                    "score": round(score, 1),
                    "reason": reason,
                }
            )

        if not is_free_lead:
            pass_score = 140.0 if is_teammate_lead else (10.0 if opponent_low else 65.0)
            options.append(
                {
                    "action": "pass",
                    "cardIds": [],
                    "cardsText": "不出",
                    "label": "不出",
                    "type": "pass",
                    "score": pass_score,
                    "reason": "让队友过牌" if is_teammate_lead else "暂不出/保留牌力",
                }
            )

        options.sort(key=lambda x: x["score"], reverse=True)
        return options[: max(1, top_k)]

    def format_summary_for_llm(self, viewer: Optional[str] = None) -> str:
        ll = self.name_of(self.landlord) if self.landlord else "未定"
        counts = " / ".join(f"{self.name_of(p)}剩{len(self.hands.get(p, []))}张" for p in self.players)
        last_txt = (
            f"{self.name_of(self.last_play['player'])}出了{self.last_play['info']['label']}({format_cards_short(self.last_play['cards'])})"
            if self.last_play
            else "新回合领出"
        )
        hand_part = ""
        if viewer and viewer in self.hands:
            role = "地主" if viewer == self.landlord else "农民"
            hand_part = f"｜你的身份：{role}｜你手牌：{format_cards_short(self.hands[viewer])}"
        return f"斗地主（倍率×{self.multiplier}）｜地主：{ll}｜{counts}｜桌上：{last_txt}{hand_part}"

    def to_dict(self) -> Dict[str, Any]:
        visible_hands: Dict[str, List[Dict[str, Any]]] = {}
        hand_counts: Dict[str, int] = {}
        for p in self.players:
            h = self.hands.get(p, [])
            hand_counts[p] = len(h)
            visible_hands[p] = h if (self.reveal_all or p == "user" or self.status == "finished") else []

        return {
            "roundId": self.round_id,
            "status": self.status,
            "players": self.players,
            "playerNames": {p: self.name_of(p) for p in self.players},
            "hands": visible_hands,
            "handCounts": hand_counts,
            "bottomCards": self.bottom_cards if self.landlord or self.reveal_all else [],
            "bottomCount": len(self.bottom_cards),
            "landlord": self.landlord,
            "landlordName": self.name_of(self.landlord) if self.landlord else "",
            "highestBid": self.highest_bid,
            "bids": self.bids,
            "currentPlayer": self.current_player,
            "currentPlayerName": self.name_of(self.current_player) if self.current_player else "",
            "lastPlay": self.last_play,
            "tablePlays": self.table_plays,
            "canPass": bool(self.status == "playing" and self.last_play is not None and self.last_play["player"] != self.current_player),
            "multiplier": self.multiplier,
            "bombCount": self.bomb_count,
            "revealAll": self.reveal_all,
            "winnerSide": self.winner_side,
            "winnerPlayer": self.winner_player,
            "winnerPlayerName": self.name_of(self.winner_player) if self.winner_player else "",
            "recentHistory": self.history[-10:],
        }
