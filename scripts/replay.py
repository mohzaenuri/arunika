"""Arunika — 30-day replay of the exact signal+guard rules on real HSKSwap history.

Fetches Swap events for a mainnet pool from the Blockscout API, rebuilds the price
series, pulls CEX fair value from CoinGecko, then walks the series with the SAME
agent.signals / agent.guards code the live agent runs. Reports the strategy P&L
after the 0.60% round-trip pool fee + $0.04 gas per trade, next to a naive baseline
(open on score >= 60 without the expectancy guard) — the Avow-style honesty check.

Usage: python3 scripts/replay.py --pool WETH --days 30
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from agent import config as C  # noqa: E402
from agent.prices import PoolReader, sqrt_price_to_price, tick_to_price  # noqa: E402
from agent.rpc import RpcClient  # noqa: E402
from agent.signals import TwapHistory, score_pool, suggest_levels, suggest_confidence  # noqa: E402
from agent.guards import check_open, check_close  # noqa: E402

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36"}
# Swap event topic0 — VERIFIED from the WETH pool's own logs on Blockscout
# (50/50 recent logs carry it): keccak("Swap(address,address,int256,int256,uint160,uint128,int24)")
SWAP_TOPIC0 = "0xc42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67"
# Swap data layout (non-indexed args): amount0, amount1, sqrtPriceX96, liquidity,
# tick — 5 words. sqrtPriceX96 is the THIRD word (bytes 64:96).


def http_json(url: str, attempts: int = 3):
    """GET JSON via curl — urllib drops mid-response on this VM (IncompleteRead);
    curl + retry is the proven pattern here."""
    import subprocess
    last = None
    for i in range(attempts):
        try:
            out = subprocess.run(
                ["curl", "-sS", "--max-time", "60", "--retry", "2",
                 "--retry-all-errors", "-A", UA["User-Agent"], url],
                capture_output=True, text=True, timeout=90)
            if out.returncode == 0 and out.stdout.strip():
                return json.loads(out.stdout)
            last = RuntimeError(f"curl rc={out.returncode}: {out.stderr[:200]}")
        except Exception as e:
            last = e
        time.sleep(2 * i)
    raise RuntimeError(f"GET failed after {attempts} tries: {url}: {last}")


def fetch_pool_logs(pool: str, base_url: str, max_pages: int = 40):
    """All logs emitted by the pool (Swap events), newest first, paginated."""
    items = []
    url = f"{base_url}/addresses/{pool}/logs"
    for _ in range(max_pages):
        data = http_json(url)
        items.extend(data.get("items", []))
        nxt = data.get("next_page_params")
        if not nxt:
            break
        qs = "&".join(f"{k}={v}" for k, v in nxt.items())
        url = f"{base_url}/addresses/{pool}/logs?{qs}"
        time.sleep(0.3)
    return items


def coingecko_history(coin_id: str, days: int):
    """Hourly (ts, usd) from CoinGecko market_chart. Returns [] on failure."""
    try:
        d = http_json(
            f"https://api.coingecko.com/api/v3/coins/{coin_id}/market_chart"
            f"?vs_currency=usd&days={days}")
        return [(ts / 1000, price) for ts, price in d.get("prices", [])]
    except Exception as e:
        print(f"coingecko {coin_id} failed: {e}")
        return []


def fair_at(history, ts: float):
    if not history:
        return None
    best = None
    for t, p in history:
        if t <= ts:
            best = p
        else:
            break
    return best


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pool", default="WETH", choices=["WETH", "WBTC", "WHSK"])
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    meta = C.POOLS_MAINNET[args.pool]
    pool = meta["pool"]
    base_url = C.NETWORKS["mainnet"]["explorer"] + "/api/v2"
    rpc = RpcClient(C.NETWORKS["mainnet"]["rpc"])
    reader = PoolReader(rpc)
    t0, t1 = reader.tokens(pool)
    base_is_t0 = t0.lower() == C.TOKENS[args.pool]["address"].lower()
    dec0 = C.TOKENS[args.pool if base_is_t0 else "USDT"]["decimals"]
    dec1 = C.TOKENS["USDT" if base_is_t0 else args.pool]["decimals"]
    print(f"pool {pool} base_is_token0={base_is_t0}")

    print("fetching Swap logs from Blockscout...")
    logs = fetch_pool_logs(pool, base_url)
    print(f"  {len(logs)} logs")
    if not logs:
        raise SystemExit("no logs — Blockscout may be rate-limiting; retry later")

    # Timestamps come from the log items themselves (block_timestamp, ISO).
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

    # Plausibility ranges per asset (a corrupted decode must not poison the series).
    PRICE_RANGE = {"WETH": (100, 10000), "WBTC": (1000, 500000), "WHSK": (0.001, 10)}
    lo, hi = PRICE_RANGE[args.pool]

    series = []  # (ts, price)
    skipped = 0
    for x in logs:
        topics = x.get("topics") or []
        if not topics or topics[0].lower() != SWAP_TOPIC0:
            skipped += 1
            continue
        data = x.get("data", "")
        if len(data) < 2 + 64 * 5:
            skipped += 1
            continue
        b = bytes.fromhex(data[2:])
        sqrt_p = int.from_bytes(b[64:96], "big")
        if sqrt_p == 0:
            skipped += 1
            continue
        price = sqrt_price_to_price(sqrt_p, dec0, dec1, invert=not base_is_t0)
        ts = parse_ts(x.get("block_timestamp"))
        if ts is None or not (lo < price < hi):
            skipped += 1
            continue
        if series and not (0.2 * series[-1][1] < price < 5 * series[-1][1]):
            skipped += 1
            continue
        series.append((ts, price))
    series.sort()
    if skipped:
        print(f"  skipped {skipped} non-Swap/unparseable logs")
    # Keep only the requested window.
    cutoff = series[-1][0] - args.days * 86400
    series = [s for s in series if s[0] >= cutoff]
    print(f"  {len(series)} swaps in the last {args.days}d "
          f"({time.strftime('%Y-%m-%d', time.localtime(series[0][0]))} .. "
          f"{time.strftime('%Y-%m-%d', time.localtime(series[-1][0]))})")
    if len(series) < 10:
        raise SystemExit("too few swaps to replay — pool is dead in this window")

    cg = coingecko_history(C.STRATEGY["cex"]["coingecko_ids"][args.pool], args.days)
    print(f"  coingecko points: {len(cg)}")

    mandate = C.DEFAULT_MANDATE
    results = {}
    for mode in ("strategy", "naive"):
        hist = TwapHistory()
        pos = None  # open position dict
        trades = []
        cash = 0.0  # realised P&L in USD (notional $20 each)
        last_open = 0
        day_loss = 0.0
        day = None
        for ts, price in series:
            # TWAP proxy: time-weighted mean of swap prices in the last 5 min.
            window = [p for t, p in series if ts - 300 <= t <= ts]
            twap = sum(window) / len(window) if window else price
            hist.add(ts, twap)
            fair = fair_at(cg, ts)
            # Momentum from history.
            snap = {"twap": twap, "spot": price}
            res = score_pool(snap, fair, hist, swaps_1h=3,
                             day_range_bps=None, now=ts, weights=C.STRATEGY["weights"])
            # Close first.
            if pos is not None:
                reason = check_close(twap, price, pos["target"], pos["stop"],
                                     pos["expiry"], int(ts), mandate["maxSpotDevBps"])
                if reason:
                    # Exit at the TWAP; fees 0.60% + $0.04 gas on $20 notional.
                    gross = 20 * (twap / pos["entry"] - 1)
                    pnl = gross - 20 * 0.006 - 0.04
                    trades.append({**pos, "exit": twap, "reason": reason, "pnl": pnl})
                    cash += pnl
                    d = int(ts // 86400)
                    day_loss = pnl if d != day else day_loss + min(0.0, pnl)
                    day = d
                    pos = None
                    continue
            # Open.
            if pos is None and res["score"] >= C.STRATEGY["min_score"]:
                target, stop = suggest_levels(twap, res["score"], None,
                                              mandate["maxStopBps"],
                                              mandate["minRewardRiskBps"])
                conf = suggest_confidence(res["score"])
                ok, reasons = check_open(
                    mandate=mandate, pool_allowed=True, cardinality=16,
                    twap=twap, spot=price, target=target, stop=stop,
                    expiry=int(ts) + 12 * 3600, now=int(ts),
                    confidence_bps=conf, amount_in=20_000000,
                    last_open_at=last_open,
                    daily_loss=int(max(0, -day_loss) * 1e6),
                    open_on_pool=False, pool_fee=meta["fee"])
                if mode == "naive":
                    ok = True  # naive baseline ignores the guard
                if ok:
                    pos = {"entry": twap, "target": target, "stop": stop,
                           "expiry": int(ts) + 12 * 3600, "opened": ts,
                           "score": res["score"], "confidence": conf}
                    last_open = int(ts)
        if pos is not None:  # mark the still-open one at the last price
            gross = 20 * (series[-1][1] / pos["entry"] - 1)
            trades.append({**pos, "exit": series[-1][1], "reason": "OPEN",
                           "pnl": gross - 20 * 0.006 - 0.04})
        wins = sum(1 for t in trades if t["pnl"] > 0)
        results[mode] = {"trades": len(trades), "wins": wins,
                         "win_rate": (wins / len(trades) * 100) if trades else 0,
                         "pnl": sum(t["pnl"] for t in trades), "list": trades}

    print("\n===== REPLAY RESULT =====")
    for mode, r in results.items():
        print(f"{mode}: {r['trades']} trades, {r['wins']} wins "
              f"({r['win_rate']:.1f}%), net P&L ${r['pnl']:+.2f} "
              f"on $20 notionals, {args.days}d")
    s, n = results["strategy"], results["naive"]
    verdict = ("STRATEGY BEATS NAIVE" if s["pnl"] > n["pnl"]
               else "strategy does not beat naive — do not claim an edge")
    print(verdict)

    out = args.out or os.path.join(ROOT, "docs",
                                   f"replay-{args.pool.lower()}-{args.days}d.md")
    lines = [f"# Replay — {args.pool}/USDT, {args.days} days (HSKSwap mainnet)",
             "", f"Pool `{pool}` · {len(series)} swaps · "
             f"fair value: CoinGecko {C.STRATEGY['cex']['coingecko_ids'][args.pool]}",
             "", "## Summary (US$20 notionals, 0.60% round-trip fee + $0.04 gas/trade)",
             "", "| mode | trades | wins | win rate | net P&L |",
             "|---|---|---|---|---|"]
    for mode, r in results.items():
        lines.append(f"| {mode} | {r['trades']} | {r['wins']} | {r['win_rate']:.1f}% | "
                     f"${r['pnl']:+.2f} |")
    lines += ["", f"**Verdict:** {verdict}", "",
              "## Trades (strategy mode)", "",
              "| opened | entry | exit | reason | score | P&L |",
              "|---|---|---|---|---|---|"]
    for t in results["strategy"]["list"][:30]:
        lines.append(f"| {time.strftime('%m-%d %H:%M', time.localtime(t['opened']))} | "
                     f"${t['entry']:.2f} | ${t['exit']:.2f} | {t['reason']} | "
                     f"{t['score']} | ${t['pnl']:+.2f} |")
    lines += ["", "_Method: TWAP = 5-min mean of swap prices; fair value = CoinGecko hourly; "
            "guards = the same agent.guards code the live agent runs. "
            "This replay is evidence, not a promise._"]
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w") as f:
        f.write("\n".join(lines) + "\n")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
