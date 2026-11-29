# Replay — WHSK/USDT, 30 days (HSKSwap mainnet)

Pool `0x4ff515761864e7838b0adb8b5b2b8b7a068905dc` · 2000 swaps · fair value: CoinGecko hashkey-ecopoints

## Summary (US$20 notionals, 0.60% round-trip fee + $0.04 gas/trade)

| mode | trades | wins | win rate | net P&L |
|---|---|---|---|---|
| strategy | 5 | 0 | 0.0% | $-0.97 |
| naive | 5 | 0 | 0.0% | $-0.97 |

**Verdict:** strategy does not beat naive — do not claim an edge

## Trades (strategy mode)

| opened | entry | exit | reason | score | P&L |
|---|---|---|---|---|---|
| 11-14 23:05 | $0.08 | $0.08 | EXPIRY | 60.1 | $-0.07 |
| 11-18 14:40 | $0.08 | $0.08 | EXPIRY | 60.5 | $-0.16 |
| 11-20 20:35 | $0.08 | $0.08 | EXPIRY | 60.8 | $-0.45 |
| 11-25 19:21 | $0.08 | $0.08 | EXPIRY | 62.9 | $-0.15 |
| 11-26 21:21 | $0.08 | $0.08 | OPEN | 61.5 | $-0.14 |

_Method: TWAP = 5-min mean of swap prices; fair value = CoinGecko hourly; guards = the same agent.guards code the live agent runs. This replay is evidence, not a promise._
