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

## 5. Live testnet run — PENDING (blocked: user testnet keys + faucet claim)

Deploy vault + seed pool on HSK testnet, run the agent + UI, execute a real test swap.
See README quickstart. Needs `agent/.env` (OWNER_PRIVATE_KEY + AGENT_PRIVATE_KEY,
testnet only) and test HSK from https://faucet.hskchain.net/faucet.

### UI smoke test — DONE 27 Nov 2026 (no chain needed)

Server started on 127.0.0.1:8787 with a dummy `agent/state.json`:
`/api/state` returned the state, `POST /api/chat {"text": "status"}` returned a
sensible help reply (no action queued — read-only), `GET /` served index.html (200).
Dummy state/inbox files removed after the test. Full live integration (agent
writing real state) rides on the testnet run above.

## Honesty rule

The submission reports the replay numbers as they are — including a negative result.
