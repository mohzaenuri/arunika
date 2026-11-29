"""Diagnostic: why does the strategy (not) fire on real mainnet data?
Mirrors scripts/replay.py's loop exactly and reports the score distribution,
premium distribution, and the guard reasons at every moment the score clears
the threshold. Usage: python3 scripts/diag_scores.py [--pool WETH] [--days 30]
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent import config as C
from agent.guards import check_open
from agent.prices import sqrt_price_to_price
from agent.signals import TwapHistory, score_pool, suggest_confidence, suggest_levels
from scripts.replay import (SWAP_TOPIC0, coingecko_history, fair_at,
                            fetch_pool_logs)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def parse_ts(v):
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).rstrip("Z")
    for fmt in ("%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S"):
        try:
            return time.mktime(time.strptime(s, fmt))
        except ValueError:
            continue
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pool", default="WETH", choices=["WETH", "WBTC", "WHSK"])
    ap.add_argument("--days", type=int, default=30)
    args = ap.parse_args()

    meta = C.POOLS_MAINNET[args.pool]
    pool = meta["pool"]
    base_url = C.NETWORKS["mainnet"]["explorer"] + "/api/v2"
    # Token order: dec0 = token0 decimals, dec1 = token1 decimals.
    # (WETH pool: token0=WETH 18dp, token1=USDT 6dp — verified from the pool.)
    if args.pool == "WETH":
        dec0, dec1, base_is_t0 = 18, 6, True   # token0=WETH, token1=USDT
    elif args.pool == "WBTC":
        dec0, dec1, base_is_t0 = 8, 6, True    # token0=WBTC, token1=USDT
    else:
        dec0, dec1, base_is_t0 = 18, 6, True   # token0=WHSK (0xB2.. < 0xF1..), token1=USDT

    logs = fetch_pool_logs(pool, base_url)
    series = []
    for x in logs:
        t = x.get("topics") or []
        if not t or t[0].lower() != SWAP_TOPIC0:
            continue
        d = x.get("data", "")
        if len(d) < 2 + 64 * 5:
            continue
        b = bytes.fromhex(d[2:])
        sp = int.from_bytes(b[64:96], "big")
        if sp == 0:
            continue
        p = sqrt_price_to_price(sp, dec0, dec1, invert=not base_is_t0)
        ts = parse_ts(x.get("block_timestamp"))
        if ts:
            series.append((ts, p))
    series.sort()
    cutoff = series[-1][0] - args.days * 86400
    series = [s for s in series if s[0] >= cutoff]
    cg = coingecko_history(C.STRATEGY["cex"]["coingecko_ids"][args.pool], args.days)

    hist = TwapHistory()
    scores, prems, comps = [], [], []
    blocked = []
    for ts, price in series:
        window = [p for t, p in series if ts - 300 <= t <= ts]
        twap = sum(window) / len(window) if window else price
        hist.add(ts, twap)
        fair = fair_at(cg, ts)
        res = score_pool({"twap": twap, "spot": price}, fair, hist, swaps_1h=3,
                         day_range_bps=None, now=ts, weights=C.STRATEGY["weights"])
        scores.append(res["score"])
        if res.get("premium_bps") is not None:
            prems.append(res["premium_bps"])
        comps.append(res.get("components", {}))
        if res["score"] >= C.STRATEGY["min_score"]:
            target, stop = suggest_levels(twap, res["score"], None,
                                          C.DEFAULT_MANDATE["maxStopBps"],
                                          C.DEFAULT_MANDATE["minRewardRiskBps"])
            conf = suggest_confidence(res["score"])
            ok, reasons = check_open(
                mandate=C.DEFAULT_MANDATE, pool_allowed=True, cardinality=16,
                twap=twap, spot=price, target=target, stop=stop,
                expiry=int(ts) + 12 * 3600, now=int(ts),
                confidence_bps=conf, amount_in=20_000000,
                last_open_at=0, daily_loss=0, open_on_pool=False,
                pool_fee=meta["fee"])
            if not ok:
                blocked.append((ts, res["score"], reasons))

    import statistics
    print(f"{args.pool}: {len(series)} swaps in {args.days}d")
    print(f"score: max {max(scores):.1f} mean {statistics.mean(scores):.1f} | "
          f">=60: {sum(1 for s in scores if s >= 60)}  >=50: {sum(1 for s in scores if s >= 50)}  "
          f">=40: {sum(1 for s in scores if s >= 40)}")
    print(f"premium bps: min {min(prems):.0f} max {max(prems):.0f} mean {statistics.mean(prems):.0f} | "
          f"<= -100: {sum(1 for x in prems if x <= -100)} of {len(prems)}")
    if comps:
        keys = comps[0].keys()
        for k in keys:
            vals = [c.get(k, 0) for c in comps]
            print(f"  component {k}: mean {statistics.mean(vals):.1f} max {max(vals):.1f}")
    print(f"moments with score >= 60: {sum(1 for s in scores if s >= 60)}, "
          f"blocked by guard: {len(blocked)}")
    for ts, sc, reasons in blocked[:10]:
        print(f"  {time.strftime('%m-%d %H:%M', time.localtime(ts))} score {sc:.0f}: {reasons}")


if __name__ == "__main__":
    main()
