# Replay — WETH/USDT, 30 days (HSKSwap mainnet)

Pool `0xb92b79ed6b370D5cFee2E14B1D0983C258304C16` · 282 swaps · fair value: CoinGecko ethereum

## Summary (US$20 notionals, 0.60% round-trip fee + $0.04 gas/trade)

| mode | trades | wins | win rate | net P&L |
|---|---|---|---|---|
| strategy | 12 | 4 | 33.3% | $-1.94 |
| naive | 12 | 4 | 33.3% | $-1.94 |

**Verdict:** strategy does not beat naive — do not claim an edge

## Trades (strategy mode)

| opened | entry | exit | reason | score | P&L |
|---|---|---|---|---|---|
| 10-30 05:40 | $2235.28 | $2235.39 | EXPIRY | 66.9 | $-0.16 |
| 11-01 10:05 | $2235.71 | $2235.72 | EXPIRY | 63.5 | $-0.16 |
| 11-01 23:12 | $2235.63 | $2273.89 | EXPIRY | 64.0 | $+0.18 |
| 11-05 21:05 | $2270.81 | $2249.15 | EXPIRY | 63.8 | $-0.35 |
| 11-13 05:56 | $1955.47 | $1939.68 | EXPIRY | 60.7 | $-0.32 |
| 11-14 20:54 | $1850.15 | $1812.53 | STOP | 66.6 | $-0.57 |
| 11-15 03:00 | $1799.25 | $1815.97 | EXPIRY | 78.9 | $+0.03 |
| 11-19 13:56 | $1783.81 | $1755.26 | EXPIRY | 63.7 | $-0.48 |
| 11-20 18:47 | $1644.56 | $1613.20 | STOP | 60.5 | $-0.54 |
| 11-21 06:37 | $1557.09 | $1611.89 | TARGET | 66.6 | $+0.54 |
| 11-23 13:56 | $1724.11 | $1778.24 | TARGET | 61.6 | $+0.47 |
| 11-23 21:46 | $1744.93 | $1708.04 | STOP | 62.8 | $-0.58 |

_Method: TWAP = 5-min mean of swap prices; fair value = CoinGecko hourly; guards = the same agent.guards code the live agent runs. This replay is evidence, not a promise._
