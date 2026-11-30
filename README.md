# Arunika — Autonomous AI Trading Agent for HSK Chain

**HSK Chain Horizon Hackathon · Seoul — Track 1: AI Agent Trading.**
Solo build by Moh Zaenuri (@zendasa). Submission deadline: **3 Dec 2026 11:00 WIB**.

Arunika is an autonomous AI trading agent that trades on **HSKSwap (Uniswap V3) on HSK Chain**.
The off-chain agent watches HSKSwap pools, scores opportunities, and proposes trades — but
**no trade happens unless the on-chain vault enforces the owner's mandate**: position caps,
stop-loss bounds, reward/risk minimums, fee-aware expectancy, cooldowns, daily loss limits
and drawdown freezes. A conversational UI shows positions and P&L in real time and lets the
owner change size, frequency, risk appetite and target assets in plain language.

> **Honest premise.** HSK Chain DeFi is extremely thin (chain-wide TVL ~$1,211, pools trade
> every few hours). A naive spread bot loses money after fees — Avow proved it with a 30-day
> replay (201 trades, −$39.33). Arunika therefore only trades when the expected edge clears
> the full round-trip cost, and every performance claim comes from a published replay, not
> from a backtest fitted in hindsight.

## Architecture (short version)

```
CEX fair value (Gate.io / CoinGecko) + Chainlink seatbelt (off-chain read)
        │   HSKSwap pools: slot0 + 5-min TWAP + recent swaps (RPC, with retry)
        ▼
┌──────────────┐   propose    ┌──────────────────────┐
│ Agent (py)   │ ───────────► │ ArunikaVault (sol)   │
│ signals+guards│  (agent key)│ mandate enforcement  │
└──────────────┘             │ swaps directly into the pool │
        ▲                    └──────────────────────┘
        │ keeper: permissionless settle (target / stop / expiry)
┌──────────────┐
│ Conversational│  chat → mandate changes (owner-signed) / status / P&L
│ UI (web)     │
└──────────────┘
```

Full design: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).
Research brief (verified chain facts): [`../hsk-track1-build-brief-20261127.md`](../hsk-track1-build-brief-20261127.md).

## Networks

|  | Mainnet | Testnet (demo) |
|---|---|---|
| Chain ID | 177 (`0xb1`) | 133 (`0x85`) |
| RPC | https://mainnet.hsk.xyz | https://testnet.hsk.xyz |
| Explorer | https://hsk.blockscout.com | https://testnet-explorer.hskchain.net |
| Faucet | — | https://faucet.hskchain.net/faucet |
| HSKSwap factory | `0x972cA9D1662F5e029cD18327D29026532E84c742` | `0x2dC2c21D1049F786C535bF9d45F999dB5474f3A0` |
| HSKSwap router | `0x2c16f75b95Cf1390c328aB70e2CEE7f4b80bD8F3` | `0xa6914E66690c6794244B5f66a09eAEbf66254237` (testnet build is modified/broken — see below; the vault does **not** use it) |

Mainnet pools (fee 3000): USDT/WETH `0xb92b79ed…304C16`, USDT/WBTC `0xd9ea2ce4…61449a`,
USDT/WHSK `0x4ff51576…8905dc`. Testnet demo uses a pool the deploy script creates and seeds
on the testnet factory above.

## Quickstart (testnet)

```bash
# 1. Contracts
npm install
npm run compile          # solc-js, outputs to build/

# 2. Agent (Python 3.12, stdlib + requests + web3)
pip install -r requirements.txt
cp agent/.env.example agent/.env   # TESTNET agent key only, never mainnet, never commit

# 3. Deploy vault + seed a demo pool on HSK testnet (needs tHSK from the faucet)
python3 scripts/deploy.py --network testnet
python3 scripts/seed_pool.py --network testnet

# 4. Run the agent + UI
python3 -m agent.main --network testnet
# UI: http://127.0.0.1:8787
```

## Strategy (one paragraph)

Score each pool on momentum (1h/4h TWAP), **premium vs CEX fair value**, pool activity and
volatility; open only when the premium (or momentum edge) exceeds the 0.60% round-trip pool
fee plus gas, the reward/risk is ≥ 1.5:1, the stop is inside the mandate cap, and the pool
price is not spiking away from its own TWAP. Positions carry a target and a stop from birth;
anyone may settle them when target, stop or expiry is reached (TWAP + spot must agree,
except the stop, which never waits). Daily loss and drawdown limits freeze new trades until
the owner unfreezes. See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) § Strategy.

## Validation

No performance claim is made without: replay of real HSKSwap swap history (30 days, via
Blockscout logs) → `strategy-tester` → `backtest-expert` → `walk-forward-validation`.
See [`scripts/replay.py`](scripts/replay.py) and [`docs/VALIDATION.md`](docs/VALIDATION.md).

## Safety

- Testnet only for the demo. No mainnet funds, no mainnet keys in this repo.
- The agent key can only open/close positions inside the vault's mandate; it can never
  withdraw funds or loosen the mandate. Only the owner key can do that.
- `.env` and keys are gitignored. Never commit a private key.

## License

MIT. Built during the HSK Chain Horizon Hackathon (27 Nov – 3 Dec 2026).
