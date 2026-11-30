# Arunika — Architecture & Strategy

## 1. The problem (stated plainly)

HSK Chain is an OP-Stack L2 with HSK as gas token and HSKSwap as its Uniswap V3 DEX.
DeFi there is extremely thin: chain-wide TVL ≈ **$1,211**, 24h chain fees ≈ $24, and the
three main HSKSwap pools trade every few hours. A round trip costs **0.60% in pool fees**
plus ~$0.04 gas. Avow — the live competitor on the same pools — proved with a 30-day
replay that a naive spread bot opens 201 trades and loses $39.33 after costs, and that
none of 88 alternative rule sets beat costs on held-out data.

So the honest design goal is **not** "an AI that prints money on HSK". It is:

1. An agent that **refuses most trades** (fee-aware expectancy filter).
2. A vault that **enforces the owner's risk rules on-chain**, so the model can never
   override them, move funds, or loosen its own limits.
3. A conversational UI that makes positions, P&L and risk controls legible and
   changeable in plain language.
4. Every performance claim backed by a **published replay** of real pool history.

## 2. Components

### 2.1 ArunikaVault (Solidity, `contracts/ArunikaVault.sol`)

Holds the funds (quote token, USDT on mainnet / test USDT on testnet) and is the **only**
contract that can swap. Two roles:

- **Owner** (the user): deposits, withdraws free balance, amends the mandate, pauses,
  unfreezes after a drawdown freeze.
- **Agent** (off-chain bot key): may only `openPosition`, `tightenStop`, `tightenMandate`.
  It can never withdraw, never loosen the mandate, never trade an unlisted pool.

**Mandate** (set at deploy, amendable by owner only):

| Field | Meaning | Default |
|---|---|---|
| `maxNotional` | max quote spent per position | $20 testnet |
| `maxDailyLoss` | max realised loss per UTC day; breaching blocks new opens until next day | $10 |
| `maxDrawdownBps` | NAV vs high-water mark; breaching freezes the vault until owner unfreezes | 1000 (10%) |
| `maxStopBps` | stop may be at most this far from entry | 1200 (12%) |
| `minRewardRiskBps` | target must offer at least this reward/risk | 150 (1.5:1) |
| `cooldownSeconds` | min seconds between opens | 300 |
| `maxHorizonSeconds` | max position lifetime | 12h |
| `maxSpotDevBps` | spot may deviate from 5-min TWAP by at most this at open/settle | 100 (1%) |
| `exitSlippageBps` | max slippage on the closing swap | 120 (1.2%) |
| `poolFee` | pool fee tier, stored per pool (3000 = 0.30% on HSKSwap) | 3000 |

The fee is stored in the mandate rather than read from `pool.fee()`: during research the
public HSK RPC returned reverts/zero for `fee()`/`getPool()` calls on verified standard
pools (see research brief), so the vault never depends on those reads. TWAP and spot come
from `pool.observe([300,0])` and `slot0`, which were verified working.

**Positions.** Each position records pool, direction (long base / short base), entry TWAP,
target, stop, expiry, notional, confidence (bps), status. Opening checks, all on-chain:

- not paused / not frozen / asset allowed / notional ≤ cap / cooldown elapsed /
  no open position on the same pool / stop inside `maxStopBps` / reward/risk ≥ minimum /
  expiry ≤ horizon / |spot − TWAP| ≤ `maxSpotDevBps` / **expectancy**:
  `p·(reward − fee) > (1−p)·(risk + fee)`.
- The swap executes in the same transaction (direct `IUniswapV3Pool.swap` call from
  the vault, which implements `uniswapV3SwapCallback` and pays tokenIn from its own
  balance). If any check or the swap fails, nothing happens.

**Settlement (permissionless, like Avow).** Anyone may call `closePosition(id)` when:

- **Target:** both the 5-min TWAP and the live price are at/past the target.
- **Stop:** either the TWAP or the live price is at/past the stop — a stop never waits.
- **Expiry:** now ≥ expiry **and** the pool is calm (|spot − TWAP| ≤ `maxSpotDevBps`), so
  nobody settles into a spike.

The closing swap uses the exit-slippage bound. Realised P&L updates the daily-loss counter
and the high-water mark; breaching the drawdown freezes the vault. Retracting early
(agent `retract`) and owner `revoke` both count as realised losses at TWAP, so a losing
position can never be hidden.

**Tightening only.** The agent may `tightenStop` (move the stop toward the entry, never
away) and `tightenMandate` (every field equal-or-stricter, assets a subset). Loosening is
owner-only and needs the owner's signature.

### 2.2 Agent (Python, `agent/`)

Runs a loop every 30 seconds:

1. **Read** — for each mandate pool: `slot0` (spot), `observe([300,0])` (5-min TWAP),
   `liquidity`, recent `Swap` events. Fair value from Gate.io / CoinGecko public tickers
   (ETH, BTC, HSK). Chainlink HSK feeds as an off-chain seatbelt: the agent refuses to
   open when the pool is >3% from a fresh Chainlink price (contracts cannot read Chainlink
   on HSK — feeds are read-whitelisted, "No access" for contracts).
2. **Score** — adapted from the author's DESK paper-trading framework (momentum 1h/4h,
   buy pressure, pool activity, volatility) plus the HSK-specific signal: **premium of the
   pool vs CEX fair value**. Score 0–100; open only at ≥ 60.
3. **Guard** — deterministic pre-trade checks mirroring the vault (so the agent never
   wastes gas on a revert): expectancy after fees, stop/reward bounds, cooldown, daily
   loss, drawdown, pool calm.
4. **Execute** — `openPosition` on the vault (agent key). The vault re-checks everything.
5. **Keeper** — scan open positions; call `closePosition` when a level is crossed.
6. **Journal** — every decision (open/pass/close + reasons) appended to `state.json` and
   the on-chain event log. The UI reads `state.json`.

RPC discipline (learned in research): the public HSK RPCs reject default-Python user
agents (HTTP 403) and drop connections; the client sends a browser UA, retries with
backoff, and never lets one failed read kill the loop.

### 2.3 Conversational UI (`ui/` + `agent/server.py`)

A single-page web UI served by the agent (stdlib `http.server`, no framework):

- **Positions & P&L, live** — open positions with entry/target/stop/expiry, realised P&L,
  NAV, daily loss vs limit, vault status (paused/frozen), pool premiums.
- **Chat** — plain-language commands parsed by rules into mandate actions:
  `pause`, `unpause`, `set size $X`, `set risk low|medium|high`, `stop trading HSK`,
  `close position #N`, `show P&L`, `what are you watching?`. Loosening commands produce a
  mandate amendment that only the **owner key** can sign (the UI shows the exact calldata
  and waits for the owner's signature — the agent never self-loosens).
- **Journal** — the decision log, newest first, with reasons.

### 2.4 Replay & validation (`scripts/replay.py`)

Fetches 30 days of `Swap` events for the mandate pools from the Blockscout API, replays
the exact signal+guard rules tick by tick, and reports: trades that would have opened,
win rate, net P&L after the 0.60% round-trip fee + gas, and the same for the naive
baseline. The replay must pass `strategy-tester` → `backtest-expert` →
`walk-forward-validation` before any performance number appears in the submission.

## 3. Strategy (detail)

**Universe.** USDT-quoted pools: WETH, WBTC, WHSK (mainnet); the seeded demo pool
(testnet). One open position per pool, max 2 open at once.

**Signals (per pool, per cycle).**
- `premium_bps` = (pool TWAP − CEX fair value) / fair value. Negative premium on a long
  = buying the base cheaper than exchanges (mean-reversion edge); positive momentum on
  premium expansion = trend edge.
- `momentum_1h`, `momentum_4h` from TWAP history (replay: from Swap events).
- `activity` = swaps in the last hour (a dead pool cannot be exited cleanly).
- `volatility` = daily TWAP range; wide stops need wide targets.
- Score = weighted sum, 0–100. Open at ≥ 60 with direction = sign of the edge.

**Fee-aware expectancy (the hard gate).** Let `p` = model confidence (calibrated from
replay, capped 50–90%), `R` = target distance, `S` = stop distance, `f` = round-trip
pool fee (0.60%) + gas in bps of notional. Open only if `p·(R − f) > (1−p)·(S + f)`
**and** `R/S ≥ 1.5` **and** `S ≤ 12%`. This is the gate that rejects the 201 losing
trades in Avow's replay — Arunika publishes its own replay with the same honesty.

**Exits.** Target / stop / expiry via the vault's permissionless settle; agent may also
`tightenStop` (trailing: at +10% move stop to breakeven, at +20% lock half the gain —
adapted from the DESK trailing ladder, USULAN-14/15).

**Risk.** Fixed $20 notional per position (testnet demo), daily loss limit $10, drawdown
freeze 10%, kill rule: if the replay/walk-forward says the edge is gone (win rate < 30%
over 50 trades with net P&L < −$10), the agent stops and says so.

## 4. What is deliberately NOT in scope

- No mainnet deployment for the demo (testnet only; mainnet only if selected for Demo Day
  / winning, per hackathon rules).
- No leverage, no perps, no cross-chain bridging.
- No LLM API key dependency at runtime: the "AI" is the calibrated scoring model +
  rule-based chat parsing. An LLM may draft journal reasons offline, but no trading
  decision depends on a hosted model being reachable.
- No custody: the vault holds funds; the agent key cannot withdraw.

## 5. Differentiation vs Avow (competitor on the same pools)

|  | Avow | Arunika |
|---|---|---|
| Idea | falsifiable prediction notes, Brier-graded | premium-vs-CEX + momentum, fee-aware expectancy |
| Trust anchor | vault + mandate + grading | vault + mandate + daily-loss/drawdown freeze |
| Settlement | permissionless | permissionless (same principle) |
| Control | mandate amendments (owner-signed) | mandate amendments + **conversational UI** (chat control, P&L live) |
| Evidence | 30-day replay, honest "no profit yet" | 30-day replay + strategy-tester/backtest-expert/walk-forward gates |
| Risk | Brier tiers | Forge-style Shield: daily loss, drawdown freeze, kill rule |

## 6. Build order & status

1. Research (done 27 Nov — brief updated with verified addresses).
2. Scaffold + vault + agent skeleton (this repo).
3. Compile vault (solc-js) + unit-test guards in Python.
4. Deploy vault + seed demo pool on testnet; faucet tHSK.
5. Run agent live on testnet; record demo video (2–4 min).
6. Replay + validation gates; write VALIDATION.md.
7. Submit Build on DoraHacks (Track 1) before 3 Dec 11:00 WIB.
