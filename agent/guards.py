"""Arunika — deterministic pre-trade guards (off-chain mirror of the vault).

The vault re-checks everything on-chain; these guards exist so the agent never wastes
gas on a transaction the vault would revert, and so the journal can explain every pass.
Same formulas as ArunikaVault.sol — keep them in sync.
"""
from __future__ import annotations


def bps_diff(a: float, b: float) -> float:
    return abs(a - b) * 10000 / b if b else float("inf")


def check_open(mandate: dict, pool_allowed: bool, cardinality: int,
               twap: float, spot: float, target: float, stop: float,
               expiry: int, now: int, confidence_bps: int, amount_in: int,
               last_open_at: int, daily_loss: int, open_on_pool: bool,
               pool_fee: int = 3000) -> tuple[bool, list[str]]:
    """Returns (ok, [reasons]). Empty reasons == pass."""
    reasons = []
    if not pool_allowed:
        reasons.append("pool not allowed")
    if cardinality <= 1:
        reasons.append("no TWAP observations (cardinality <= 1)")
    if amount_in <= 0 or amount_in > mandate["maxNotional"]:
        reasons.append("notional outside mandate")
    if now < last_open_at + mandate["cooldownSeconds"]:
        reasons.append("cooldown")
    if open_on_pool:
        reasons.append("position already open on this pool")
    if expiry <= now or expiry > now + mandate["maxHorizonSeconds"]:
        reasons.append("horizon")
    if not (5000 <= confidence_bps <= 9000):
        reasons.append("confidence outside 50-90%")
    if daily_loss >= mandate["maxDailyLoss"]:
        reasons.append("daily loss limit reached")
    if twap is None or spot is None or twap <= 0 or spot <= 0:
        reasons.append("missing price")
        return False, reasons
    if bps_diff(spot, twap) > mandate["maxSpotDevBps"]:
        reasons.append(f"spot deviates {bps_diff(spot, twap):.0f} bps from TWAP (spike)")
    if stop >= twap:
        reasons.append("stop above entry")
        return False, reasons
    if target <= twap:
        reasons.append("target below entry")
        return False, reasons
    risk = twap - stop
    reward = target - twap
    if risk * 10000 / twap > mandate["maxStopBps"]:
        reasons.append("stop too wide")
    # reward/risk as a percentage: 150 = 1.5:1. (reward*10000/risk would be in
    # bps-of-ratio and would let any ratio >= 1.5% pass — wrong scale.)
    # The -0.01 tolerance is float noise only: the vault does exact integer math,
    # and a 1.5000:1 ratio must not fail because 1.03/0.98 rounds to 149.9999.
    if reward * 100 / risk < mandate["minRewardRiskBps"] - 0.01:
        reasons.append("reward/risk below minimum")
    # Fee-aware expectancy: p*(reward - fee) > (1-p)*(risk + fee).
    fee_bps = pool_fee * 2 / 100  # round trip, in bps of entry
    fee_amt = twap * fee_bps / 10000
    reward_net = max(0.0, reward - fee_amt)
    risk_gross = risk + fee_amt
    if confidence_bps * reward_net <= (10000 - confidence_bps) * risk_gross:
        reasons.append("negative expectancy after fees")
    return (len(reasons) == 0), reasons


def check_close(twap: float, spot: float, target: float, stop: float,
                expiry: int, now: int, max_spot_dev_bps: int) -> str | None:
    """Returns 'TARGET' | 'STOP' | 'EXPIRY' when a level is reached, else None.
    Mirrors the vault: target needs TWAP + spot; stop needs either; expiry needs calm."""
    if twap is None or spot is None:
        return None
    if now >= expiry:
        if bps_diff(spot, twap) <= max_spot_dev_bps:
            return "EXPIRY"
        return None  # pool not calm: wait
    if twap <= stop or spot <= stop:
        return "STOP"
    if twap >= target and spot >= target:
        return "TARGET"
    return None
