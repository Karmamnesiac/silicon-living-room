"""Automated tests for Silicon Living Room OSS edition."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engines.agent_runner import _extract_meaningful_error, is_quota_or_rate_error
from engines.config_loader import load_config
from engines.doudizhu_game import DoudizhuGame, analyze_hand, can_beat, make_deck
from engines.gomoku_game import GomokuGame
from server import RoomController


def test_gomoku() -> None:
    cfg = load_config()
    g = GomokuGame(cfg.valid_players, cfg.player_names)
    g.start("nova", "luna")
    steps = 0
    while g.status == "playing" and steps < 140:
        p = g.current_player
        assert p is not None
        move = g.rank_candidate_moves(p, top_k=3)[0]
        g.apply_move(p, move["r"], move["c"])
        steps += 1
    assert g.status == "finished" or steps == 140

    # Critical block detection
    g2 = GomokuGame(cfg.valid_players, cfg.player_names)
    g2.start("user", "nova")
    for i in range(4):
        g2.apply_move("user", 7, 3 + i)
        g2.apply_move("nova", i * 3, 0)
    g2.apply_move("user", 14, 14)
    block = g2.rank_candidate_moves("nova", top_k=1)[0]
    assert (block["r"], block["c"]) in ((7, 2), (7, 7)), f"Expected critical block, got {block}"

    # Verify non-repetitive opening / midgame variety across 5 fresh games
    traces = set()
    for _ in range(5):
        gv = GomokuGame(cfg.valid_players, cfg.player_names)
        gv.start("nova", "luna")
        seq = []
        for _ in range(10):
            p = gv.current_player
            assert p is not None
            mv = gv.pick_hybrid_move(p)
            assert mv is not None
            gv.apply_move(p, mv["r"], mv["c"])
            seq.append(mv["coord"])
        traces.add(tuple(seq))
    assert len(traces) >= 4, f"Expected varied Gomoku games, got {len(traces)} unique out of 5"
    print(f"  [OK] Gomoku simulation ({steps} moves), critical block & variety ({len(traces)}/5 unique)")


def test_doudizhu() -> None:
    cfg = load_config()
    deck = make_deck()
    by_rank = {}
    for c in deck:
        by_rank.setdefault(c["rank"], []).append(c)

    assert analyze_hand([by_rank[3][0]])["type"] == "single"
    assert analyze_hand(by_rank[4][:2])["type"] == "pair"
    assert analyze_hand(by_rank[5][:3])["type"] == "triple"
    assert analyze_hand(by_rank[5][:3] + [by_rank[3][0]])["type"] == "triple_one"
    assert analyze_hand(by_rank[5][:3] + by_rank[6][:2])["type"] == "triple_two"
    assert analyze_hand([by_rank[r][0] for r in range(3, 8)])["type"] == "straight"
    assert analyze_hand([by_rank[r][0] for r in range(11, 16)]) is None
    assert analyze_hand(by_rank[3][:2] + by_rank[4][:2] + by_rank[5][:2])["type"] == "pair_straight"
    assert analyze_hand(by_rank[7][:3] + by_rank[8][:3])["type"] == "plane"
    assert analyze_hand(by_rank[7][:3] + by_rank[8][:3] + [by_rank[3][0], by_rank[4][0]])["type"] == "plane_single"
    assert analyze_hand(by_rank[7][:3] + by_rank[8][:3] + by_rank[3][:2] + by_rank[4][:2])["type"] == "plane_pair"
    assert analyze_hand(by_rank[9][:4])["type"] == "bomb"
    assert analyze_hand([by_rank[16][0], by_rank[17][0]])["type"] == "rocket"
    assert can_beat(analyze_hand(by_rank[9][:4]), analyze_hand([by_rank[r][0] for r in range(3, 8)]))
    assert can_beat(analyze_hand([by_rank[16][0], by_rank[17][0]]), analyze_hand(by_rank[9][:4]))

    for _ in range(3):
        d = DoudizhuGame(cfg.valid_players, cfg.player_names)
        d.start(["nova", "moss", "luna"])
        while d.status == "bidding":
            p = d.current_player
            assert p is not None
            d.apply_bid(p, d.choose_bid(p))
        plays = 0
        while d.status == "playing" and plays < 300:
            p = d.current_player
            assert p is not None
            opt = d.rank_candidate_plays(p, top_k=3)[0]
            if opt["action"] == "pass":
                d.apply_pass(p)
            else:
                d.apply_play(p, opt["cardIds"])
            plays += 1
        assert d.status == "finished"
    print("  [OK] Doudizhu 14 hand types & 3 full simulations")


def test_routing_and_circuit_breaker() -> None:
    cfg = load_config()
    ctrl = RoomController(cfg)
    ctrl.muted_agents = {}
    assert ctrl.plan_speakers("hello everyone", 3) == ["nova", "moss", "luna"]
    assert ctrl.plan_speakers("@luna @nova hi", 4) == ["luna", "nova", "luna", "nova"]

    ctrl.muted_agents = {"luna": "quota cooldown"}
    assert ctrl.plan_speakers("@all hello", 3) == ["nova", "moss", "nova"]
    assert ctrl.plan_speakers("@luna ping", 2) == []

    assert is_quota_or_rate_error("HTTP 429: usage limit reached")
    err = _extract_meaningful_error("", "OpenAI Codex v0.172.0\n--------\nError: rate limit exceeded")
    assert "OpenAI Codex" not in err and "rate limit" in err.lower()
    print("  [OK] Mention routing, sleep mute & quota circuit breaker")


if __name__ == "__main__":
    print("Running Silicon Living Room OSS test suite...")
    test_gomoku()
    test_doudizhu()
    test_routing_and_circuit_breaker()
    print("ALL TESTS PASSED!")
