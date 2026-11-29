"""Arunika — keeper: scan open positions and settle the ones whose level is reached.

Settlement is permissionless on the vault; the keeper just pays the gas and calls
closePosition. Levels are checked against TWAP + spot (mirrors guards.check_close).
"""
from __future__ import annotations

from .guards import check_close


def run_keeper(reader, vault, executor, pools: dict, now: int) -> list[dict]:
    """Check every open position; close the due ones. Returns a list of actions taken."""
    actions = []
    try:
        mandate = vault.mandate()
    except Exception as e:
        return [{"error": f"keeper: cannot read mandate: {e}"}]
    for pos in vault.open_positions():
        pid = pos["id"]
        pool = pos["pool"]
        meta = pools.get(pool)
        if meta is None:
            continue
        try:
            snap = reader.snapshot(pool, meta["base"], meta["quote"])
        except Exception as e:
            actions.append({"id": pid, "action": "skip", "reason": f"pool read failed: {e}"})
            continue
        reason = check_close(
            snap.get("twap"), snap.get("spot"),
            pos["targetX18"] / 1e18, pos["stopX18"] / 1e18,
            pos["expiry"], now, mandate["maxSpotDevBps"],
        )
        if reason is None:
            continue
        try:
            receipt = executor.close(pid)
            actions.append({"id": pid, "action": f"close:{reason}",
                            "tx": receipt.transactionHash.hex(),
                            "status": receipt.status})
        except Exception as e:
            actions.append({"id": pid, "action": f"close:{reason}",
                            "error": str(e)})
    return actions
