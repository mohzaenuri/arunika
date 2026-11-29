"""Arunika — signal engine.

Adapted from the author's DESK paper-trading framework (momentum / buy pressure /
pool activity + fee-aware expectancy), re-based on HSKSwap pool data instead of GMGN:
the primary edge on HSK is the premium of the pool TWAP vs CEX fair value, because
the pools are thin and mean-revert toward the exchanges.

v1 is LONG-only. Confidence is an uncalibrated prior (50-80%) until the 30-day replay
calibrates it — see scripts/replay.py. Never quote a confidence the replay has not earned.
"""
from __future__ import annotations

import math
from collections import deque


def _clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


class TwapHistory:
    """In-memory TWAP history per pool: (timestamp, twap). Used for momentum."""

    def __init__(self, maxlen: int = 20000):
        self.series = deque(maxlen=maxlen)

    def add(self, ts: float, twap: float):
        self.series.append((ts, twap))

    def momentum_bps(self, ts: float, lookback_s: float):
        """(twap_now - twap_then) / twap_then in bps, or None if no data."""
        if not self.series:
            return None
        target = ts - lookback_s
        then = None
        for t, v in self.series:
            if t <= target:
                then = v
            else:
                break
        now = self.series[-1][1]
        if then is None or then <= 0:
            return None
        return (now - then) / then * 10000


def score_pool(snapshot: dict, fair: float | None, history: TwapHistory,
               swaps_1h: int, day_range_bps: float | None, now: float,
               weights: dict) -> dict:
    """Score one pool. Returns {score, components, direction, edge_bps}."""
    twap = snapshot.get("twap")
    spot = snapshot.get("spot")
    if twap is None or spot is None or fair is None or fair <= 0:
        return {"score": 0, "reason": "missing twap/spot/fair value", "direction": None}

    premium_bps = (twap - fair) / fair * 10000

    # 1) Premium (mean reversion, long-only): buying below fair value scores.
    #    premium -200 bps -> 1.0, 0 -> 0.5, +200 -> 0.0.
    premium_c = _clamp((200 - premium_bps) / 400)
    # 2) Momentum 1h / 4h (positive momentum scores for longs).
    m1h = history.momentum_bps(now, 3600)
    m4h = history.momentum_bps(now, 4 * 3600)
    mom1_c = _clamp(((m1h or 0) + 200) / 400)
    mom4_c = _clamp(((m4h or 0) + 200) / 400)
    # 3) Activity: a dead pool cannot be exited cleanly.
    act_c = _clamp(swaps_1h / 5)
    # 4) Volatility regime: too quiet to clear fees -> 0; too wild -> 0.5.
    if day_range_bps is None:
        vol_c = 0.5
    elif day_range_bps < 20:
        vol_c = 0.0
    elif day_range_bps <= 300:
        vol_c = 1.0
    else:
        vol_c = 0.5

    score = (
        weights.get("premium", 40) * premium_c
        + weights.get("momentum_1h", 25) * mom1_c
        + weights.get("momentum_4h", 15) * mom4_c
        + weights.get("activity", 10) * act_c
        + weights.get("volatility", 10) * vol_c
    )
    return {
        "score": round(score, 1),
        "direction": "LONG",
        "premium_bps": round(premium_bps, 1),
        "momentum_1h_bps": None if m1h is None else round(m1h, 1),
        "momentum_4h_bps": None if m4h is None else round(m4h, 1),
        "swaps_1h": swaps_1h,
        "day_range_bps": day_range_bps,
        "components": {
            "premium": round(premium_c, 2),
            "momentum_1h": round(mom1_c, 2),
            "momentum_4h": round(mom4_c, 2),
            "activity": round(act_c, 2),
            "volatility": round(vol_c, 2),
        },
    }


def suggest_levels(entry: float, score: float, day_range_bps: float | None,
                   max_stop_bps: int = 1200, min_reward_risk_bps: int = 150):
    """Target/stop from entry. Stop scales with volatility (min 2%, max = mandate cap);
    target = 1.5x the stop distance (the mandate minimum). Returns (target, stop)."""
    vol = day_range_bps or 100
    stop_dist_bps = _clamp(vol * 0.5, 200, max_stop_bps)
    reward_dist_bps = stop_dist_bps * min_reward_risk_bps / 100
    target = entry * (1 + reward_dist_bps / 10000)
    stop = entry * (1 - stop_dist_bps / 10000)
    return target, stop


def suggest_confidence(score: float) -> int:
    """Uncalibrated prior: score 60 -> 68%, score 100 -> 80%. The replay calibrates."""
    return int(5000 + score * 30)
