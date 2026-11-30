# Validation — how Arunika earns the right to claim anything

No performance number goes into the submission without passing these gates, in order:

## 1. Replay (real history, real rules) — DONE 27 Nov 2026

```
python3 scripts/replay.py --pool WETH --days 30
python3 scripts/replay.py --pool WBTC --days 30
python3 scripts/replay.py --pool WHSK --days 30
```

- Source: `Swap` events from the HSKSwap pools on HSK mainnet (Blockscout API),
  TWAP = 5-min mean of swap prices, fair value = CoinGecko hourly.
- Rules: the SAME `agent.signals` / `agent.guards` code the live agent runs.
- Costs: 0.60% round-trip pool fee + $0.04 gas per trade, $20 notionals.

### Results (30 days, 28 Oct – 27 Nov 2026)

| pool | strategy trades | wins | net P&L | naive trades | naive P&L | verdict |
|---|---|---|---|---|---|---|
| WETH/USDT | 12 | 4 (33%) | **-$1.94** | 12 | -$1.94 | no edge |
| WBTC/USDT | 9 | 3 (33%) | **-$1.83** | 9 | -$1.83 | no edge |
| WHSK/USDT | 5 | 0 (0%) | **-$0.97** | 5 | -$0.97 | no edge |
| **Total** | **26** | **7 (27%)** | **-$4.74** | 26 | -$4.74 | **no edge** |

**The strategy does not beat the naive baseline on any pool.** The loss is almost
entirely fees: 26 trades × ($0.12 pool fee + $0.04 gas) = $4.16 of the $4.74.
The premium-vs-CEX + momentum signal does not overcome a 0.60% round-trip fee
on HSK's thin pools. This is reported as-is in the submission — the same honesty
standard Avow published (their 30-day replay: naive bot −$39.33, no edge found).

Caveats:
- WBTC's pool has observation cardinality 1, so the live agent would refuse it
  (no on-chain TWAP). The replay uses a 5-min mean of swap prices as a TWAP proxy,
  so the WBTC replay overstates what the live agent could do.
- WHSK's first run returned 0 trades because the CoinGecko ID in config was wrong
  (`hashkey-platform-token` → no data); fixed to `hashkey-ecopoints`, re-run: 5 trades.

### Bugs the replay caught (fixed 27 Nov)

1. **Positional-args misalignment in `check_open` calls** (replay.py, diag_scores.py,
   agent/main.py): the callers passed `(expiry, conf, amount_in, last_open, ...)` but
   the signature is `(expiry, now, confidence_bps, amount_in, last_open_at, ...)`.
   Every score≥60 moment was refused with nonsense reasons — the first replay
   showed 0 strategy trades and looked like a strategy result. It was a harness bug.
   Fix: all three call sites now use **keyword arguments**. The unit tests used
   keywords all along, which is why they passed while the replay was broken.
2. **reward/risk float boundary**: a 1.5000:1 ratio failed the guard as 149.9999
   (float rounding of 1.03/0.98). Fix: 0.01 tolerance in `guards.py`; the vault
   does exact integer math and never had this problem.
3. **Swap topic0 + data layout**: the published Swap topic hash in my notes had a
   wrong tail; the real topic0 is `0xc42079f9…fbcca67` (verified from the pool's
   own logs) and sqrtPriceX96 is the THIRD data word, not the first.
4. **Blockscout drops**: urllib hit IncompleteRead on ~140 KB log pages; replay now
   fetches via curl with retries.

## 2. strategy-tester (already installed) — NOT RUN, with reason

A strategy-tester run must be pre-registered BEFORE the data is seen; the replay
results are already known (26 trades, no edge), so a "pre-registered" run now would
be post-hoc theatre. The skill's own rules require prior looks to be declared and
raise N — and with 30 days of data (the day is the unit: ~30 observations) a
Deflated Sharpe would be INCONCLUSIVE regardless. The replay in §1 IS the test,
run with the same signal/guard code, and it returned no edge. Re-running the same
question through a second harness on the same 30 days adds no information.
Decision recorded 27 Nov 2026; revisit only on fresh, unseen data (e.g. a longer
window or a new pool).

## 3. backtest-expert (already installed) — DONE 27 Nov 2026

```
python3 <skill>/scripts/evaluate_backtest.py --total-trades 26 --win-rate 26.9 \
  --avg-win-pct 1.65 --avg-loss-pct 1.86 --max-drawdown-pct 14.4 \
  --years-tested 0 --num-parameters 8 --slippage-tested --output-dir reports/
```

- **Decision: NOT_EVALUABLE** (legacy verdict: Abandon), quality score **32/100**.
- Blocking reasons: `small_sample` (26 < 30 trades), `negative_expectancy`
  (-0.916% per trade), `short_test_period` (30 days, minimum 5 years).
- Red flags: only 26 trades; 8 parameters (curve-fitting risk); negative expectancy.
- Inputs (from the three replay reports): 26 trades, 7 wins (26.9%), avg win
  +1.65% (+$0.33), avg loss -1.86% (-$0.37), profit factor 0.327, worst
  per-pool drawdown 14.4% (WBTC, -$2.88 on $20 notional). Slippage/friction
  WAS modelled (0.60% fee + $0.04 gas per trade).
- Report: `reports/backtest_eval_2026-11-27_131820.json` + `.md`.

## 4. walk-forward-validation (already installed) — NOT RUN, with reason

Rolling/expanding windows + PBO on 26 trades over 30 days would put ~5 trades
per window — no window could estimate anything. Same small-sample ground as §3
(`NOT_EVALUABLE`). Revisit only with a materially longer history.

## 5. Live testnet run — DONE (first position opened 29 Nov 2026)

Deployed vault v2 + seeded pool on HSK testnet, agent running + UI on 127.0.0.1:8787.
Vault v2 `0xDA7E2d1e58EE43e3c24Db1794C35fFD761B5EC40`, pool
`0xBA072AD6A23316783BB4d27970d711cff674C2EE` (WETH/USDT, fee 3000), 100 test USDT
deposited. **29 Nov 14:00:57 WIB: first live position OPENED** — LONG WETH $20,
entry (TWAP) $1,614.59, target $1,669.48, stop $1,582.29, score 65.0,
tx `5613310a68a0091127…`; verified on-chain (`positionCount` 1, 0.01234 WETH,
NAV $99.93). Position closes on target / stop / expiry (≤12 h) — settlement
verification pending at time of writing.

### Chain facts found during the live run (all verified, not assumed)

1. **HSK testnet SwapRouter02 is broken — do not use it.** Verified build is
   modified: `exactInputSingle` takes 7 fields (no `amountOutMinimum`,
   selector `0x04e45aaf`, not the standard `0x414bf389`); the standard
   selectors are absent from the dispatcher bytecode. A 7-field swap reverts
   on-chain (tx `0x5c0d4b5c…`, status 0). The vault was rewritten to swap
   **directly into the pool** (`IUniswapV3Pool.swap` + `uniswapV3SwapCallback`);
   a direct swap works (SwapProbe `0xEe93D26329Cd772603675B132E8A0bEed5DAd77F`,
   1 USDT→WETH, status 1). The pool itself is a standard V3 pool (init code
   hash `0xe34f…` reproduces its address).
2. **`observe(uint32[])` selector was wrong in the agent** — `prices.py` used
   `0x88317357`; the real selector is `0x883bdbfd` (keccak + pool dispatcher).
   Every `observe` call reverted with no data on EVERY HSK testnet pool, which
   looked like a broken oracle. It was a one-line selector bug. Fixed 29 Nov;
   TWAP now reads (spot $1,700.08, TWAP $1,700.08 on the seeded pool).
3. **Reward/risk at exactly 1.50:1 reverts on-chain when the TWAP drifts.**
   The agent computed levels from a TWAP snapshot; the vault re-checks the
   ratio against the TWAP it reads at execution time, and a rising TWAP (the
   pool was converging after a price move) pushed the ratio below 150.
   Fix: the agent targets 1.70:1 (mandate minimum + 20 bps) — the vault stays
   strict at ≥1.50:1. Same float-boundary family as §1 bug 2, but on-chain.
4. **The seeded pool is thin** — selling 1.5 WETH moved the price −11%
   ($1,700 → $1,508); buying it back cost ~1,050 test USDT. Price was
   repositioned to ~$1,615 (TWAP premium ≈ −2% vs CoinGecko fair ~$1,649,
   inside the 3% guard) so the agent could open under its own rules.
   The repositioning is a demo-setup action on testnet tokens, disclosed here,
   not a strategy result.

### UI smoke test — DONE 27 Nov 2026 (no chain needed)

Server started on 127.0.0.1:8787 with a dummy `agent/state.json`:
`/api/state` returned the state, `POST /api/chat {"text": "status"}` returned a
sensible help reply (no action queued — read-only), `GET /` served index.html (200).
Dummy state/inbox files removed after the test. Full live integration (agent
writing real state) rides on the testnet run above.

## Honesty rule

The submission reports the replay numbers as they are — including a negative result.
