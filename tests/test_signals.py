"""Unit tests for agent.signals — pure python, no chain needed.
Run: python3 tests/test_signals.py
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent import config as C
from agent.signals import TwapHistory, score_pool, suggest_levels, suggest_confidence


def test_missing_data_scores_zero():
    h = TwapHistory()
    r = score_pool({"twap": None, "spot": 1700.0}, 1700.0, h, 0, None,
                   time.time(), C.STRATEGY["weights"])
    assert r["score"] == 0
    print("ok: missing TWAP scores 0")


def test_cheap_pool_scores_high():
    h = TwapHistory()
    now = time.time()
    # Flat history (no momentum), pool 2% below fair value, active.
    for i in range(10):
        h.add(now - 3600 + i * 60, 1700.0)
    r = score_pool({"twap": 1666.0, "spot": 1666.0}, 1700.0, h, 5, 100.0,
                   now, C.STRATEGY["weights"])
    assert r["score"] >= 60, r
    assert r["direction"] == "LONG"
    assert r["premium_bps"] == -200.0, r
    print(f"ok: pool 200 bps below fair scores {r['score']}")


def test_expensive_pool_scores_low():
    h = TwapHistory()
    now = time.time()
    for i in range(10):
        h.add(now - 3600 + i * 60, 1700.0)
    r = score_pool({"twap": 1768.0, "spot": 1768.0}, 1700.0, h, 5, 100.0,
                   now, C.STRATEGY["weights"])
    assert r["score"] < 60, r
    print(f"ok: pool 400 bps above fair scores {r['score']}")


def test_levels_and_confidence():
    target, stop = suggest_levels(1700.0, 70, 100.0)
    assert stop < 1700.0 < target
    assert (1700.0 - stop) / 1700.0 * 10000 <= C.DEFAULT_MANDATE["maxStopBps"]
    assert (target - 1700.0) / (1700.0 - stop) >= 1.5
    conf = suggest_confidence(70)
    assert 5000 <= conf <= 9000
    print(f"ok: levels target ${target:.2f} stop ${stop:.2f}, confidence {conf/100:.0f}%")


def test_momentum():
    h = TwapHistory()
    now = time.time()
    h.add(now - 7200, 1600.0)
    h.add(now - 3600, 1650.0)
    h.add(now, 1700.0)
    m = h.momentum_bps(now, 3600)
    assert m is not None and abs(m - (1700 - 1650) / 1650 * 10000) < 1, m
    print(f"ok: 1h momentum {m:.0f} bps")


if __name__ == "__main__":
    test_missing_data_scores_zero()
    test_cheap_pool_scores_high()
    test_expensive_pool_scores_low()
    test_levels_and_confidence()
    test_momentum()
    print("ALL SIGNAL TESTS PASSED")
