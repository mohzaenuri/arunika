"""Unit tests for agent.guards — pure python, no chain needed.
Run: python3 tests/test_guards.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent import config as C
from agent.guards import check_open, check_close

M = C.DEFAULT_MANDATE


def base_kwargs(**over):
    kw = dict(mandate=M, pool_allowed=True, cardinality=16,
              twap=1700.0, spot=1700.0, target=1700 * 1.06, stop=1700 * 0.96,
              expiry=10 ** 9 + 3600, now=10 ** 9, confidence_bps=7000,
              amount_in=20_000000, last_open_at=0, daily_loss=0,
              open_on_pool=False, pool_fee=3000)
    kw.update(over)
    return kw


def test_open_passes():
    ok, reasons = check_open(**base_kwargs())
    assert ok, reasons
    print("ok: sane trade passes")


def test_negative_expectancy_refused():
    # Confidence 50% with reward/risk 1.5:1 AFTER the 0.60% fee is negative EV.
    ok, reasons = check_open(**base_kwargs(confidence_bps=5000, target=1700 * 1.03,
                                           stop=1700 * 0.98))
    assert not ok and any("expectancy" in r for r in reasons), reasons
    print("ok: negative expectancy refused")


def test_stop_too_wide():
    ok, reasons = check_open(**base_kwargs(stop=1700 * 0.80))
    assert not ok and any("stop too wide" in r for r in reasons), reasons
    print("ok: stop too wide refused")


def test_reward_risk_too_low():
    ok, reasons = check_open(**base_kwargs(target=1700 * 1.02, stop=1700 * 0.96))
    assert not ok and any("reward/risk" in r for r in reasons), reasons
    print("ok: reward/risk below minimum refused")


def test_spot_spike():
    ok, reasons = check_open(**base_kwargs(spot=1700 * 1.05))
    assert not ok and any("spike" in r for r in reasons), reasons
    print("ok: spot spike refused")


def test_cooldown_and_daily_loss():
    ok, r1 = check_open(**base_kwargs(last_open_at=10 ** 9 - 60))
    assert not ok and any("cooldown" in r for r in r1)
    ok, r2 = check_open(**base_kwargs(daily_loss=M["maxDailyLoss"]))
    assert not ok and any("daily loss" in r for r in r2)
    print("ok: cooldown + daily loss refused")


def test_no_twap():
    ok, reasons = check_open(**base_kwargs(cardinality=1))
    assert not ok and any("TWAP" in r for r in reasons), reasons
    print("ok: pool without TWAP refused")


def test_close_levels():
    now = 10 ** 9
    assert check_close(1800, 1800, 1750, 1600, now + 3600, now, 100) == "TARGET"
    assert check_close(1700, 1590, 1750, 1600, now + 3600, now, 100) == "STOP"  # spot alone stops
    assert check_close(1590, 1700, 1750, 1600, now + 3600, now, 100) == "STOP"  # twap alone stops
    assert check_close(1700, 1700, 1750, 1600, now + 3600, now, 100) is None
    # Expiry needs a calm pool.
    assert check_close(1700, 1700, 1750, 1600, now, now, 100) == "EXPIRY"
    assert check_close(1700, 1800, 1750, 1600, now, now, 100) is None  # spike: wait
    print("ok: close levels (target/stop/expiry/calm) behave")


if __name__ == "__main__":
    test_open_passes()
    test_negative_expectancy_refused()
    test_stop_too_wide()
    test_reward_risk_too_low()
    test_spot_spike()
    test_cooldown_and_daily_loss()
    test_no_twap()
    test_close_levels()
    print("ALL GUARD TESTS PASSED")
