# Replay — WBTC/USDT, 30 days (HSKSwap mainnet)

Pool `0xd9ea2ce468957ba49ccc38c4758ed6ecd561449a` · 87 swaps · fair value: CoinGecko bitcoin

## Summary (US$20 notionals, 0.60% round-trip fee + $0.04 gas/trade)

| mode | trades | wins | win rate | net P&L |
|---|---|---|---|---|
| strategy | 9 | 3 | 33.3% | $-1.83 |
| naive | 9 | 3 | 33.3% | $-1.83 |

**Verdict:** strategy does not beat naive — do not claim an edge

## Trades (strategy mode)

| opened | entry | exit | reason | score | P&L |
|---|---|---|---|---|---|
| 10-29 23:45 | $79515.36 | $76827.12 | EXPIRY | 66.9 | $-0.84 |
| 11-01 01:09 | $76838.05 | $77144.61 | EXPIRY | 61.5 | $-0.08 |
| 11-01 14:21 | $77141.58 | $77455.47 | EXPIRY | 61.6 | $-0.08 |
| 11-04 15:04 | $78534.53 | $79358.86 | EXPIRY | 60.0 | $+0.05 |
| 11-05 15:15 | $78896.74 | $77059.57 | STOP | 60.7 | $-0.63 |
| 11-15 02:55 | $63564.23 | $63345.57 | EXPIRY | 76.0 | $-0.23 |
| 11-20 18:12 | $59220.14 | $56511.44 | STOP | 63.5 | $-1.07 |
| 11-22 09:31 | $59141.38 | $61830.80 | EXPIRY | 76.8 | $+0.75 |
| 11-26 12:40 | $59126.64 | $60463.37 | EXPIRY | 71.0 | $+0.29 |

_Method: TWAP = 5-min mean of swap prices; fair value = CoinGecko hourly; guards = the same agent.guards code the live agent runs. This replay is evidence, not a promise._
