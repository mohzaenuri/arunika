"""Arunika — configuration. All chain facts verified live from the VM, 27 Nov 2026.
See ../hsk-track1-build-brief-20261127.md for the evidence trail.
"""
from __future__ import annotations

# ---------------------------------------------------------------- networks
NETWORKS = {
    "mainnet": {
        "chain_id": 177,
        "rpc": "https://mainnet.hsk.xyz",
        "explorer": "https://hsk.blockscout.com",
        "factory": "0x972cA9D1662F5e029cD18327D29026532E84c742",
        "router": "0x2c16f75b95Cf1390c328aB70e2CEE7f4b80bD8F3",
    },
    "testnet": {
        "chain_id": 133,
        "rpc": "https://testnet.hsk.xyz",
        "explorer": "https://testnet-explorer.hskchain.net",
        "faucet": "https://faucet.hskchain.net/faucet",
        "factory": "0x2dC2c21D1049F786C535bF9d45F999dB5474f3A0",
        "router": "0xa6914E66690c6794244B5f66a09eAEbf66254237",
    },
}

# ---------------------------------------------------------------- tokens (mainnet; testnet tokens are deployed by seed_pool.py)
TOKENS = {
    "USDT": {"address": "0xF1B50ed67a9e2cc94ad3c477779e2d4cbFf9029", "decimals": 6, "symbol": "USDT"},
    "WETH": {"address": "0xefd4bC9aFd210517803f293AbabD701cAEecdfd0", "decimals": 18, "symbol": "WETH"},
    "WBTC": {"address": "0x6119CA49a79f5825C8B345F8d7aC36B272565b14", "decimals": 8, "symbol": "WBTC"},
    "WHSK": {"address": "0xB210D2120d57b758EE163cFfb43e73728c471Cf1", "decimals": 18, "symbol": "WHSK"},
    "USDC.e": {"address": "0x054ed45810dbbab8b27668922d110669c9d88d0a", "decimals": 6, "symbol": "USDC.e"},
}

# ---------------------------------------------------------------- mainnet pools (fee 3000; proven by PoolCreated logs)
POOLS_MAINNET = {
    "WETH": {
        "pool": "0xb92b79ed6b370D5cFee2E14B1D0983C258304C16",
        "base": "WETH", "quote": "USDT", "fee": 3000,
    },
    "WBTC": {
        "pool": "0xd9ea2ce468957ba49ccc38c4758ed6ecd561449a",
        "base": "WBTC", "quote": "USDT", "fee": 3000,
        # NOTE: WBTC pool observation cardinality is 1 (Avow) — TWAP unavailable
        # until someone raises it. The agent skips pools it cannot TWAP.
    },
    "WHSK": {
        "pool": "0x4ff515761864e7838b0adb8b5b2b8b7a068905dc",
        "base": "WHSK", "quote": "USDT", "fee": 3000,
    },
}

# Testnet demo pool is created + seeded by scripts/seed_pool.py; its address is
# written to agent/testnet_pool.json at deploy time and read by the agent.
TESTNET_POOL_FILE = "testnet_pool.json"

# ---------------------------------------------------------------- Chainlink feeds on HSK (read-whitelisted: contracts CANNOT
# read them; the agent reads them off-chain as a seatbelt only).
# Full addresses not yet pinned (Avow lists them truncated: ETH/USD 0xbB091f...5E0242,
# BTC/USD 0x204ED5...50360F, HSK/USD 0x86CE42...8A224b). Until pinned, the seatbelt
# uses CEX fair value (Gate.io / CoinGecko) with the same 3% rule.
CHAINLINK_FEEDS = {}  # e.g. {"ETH": "0x...", "BTC": "0x...", "HSK": "0x..."}

# ---------------------------------------------------------------- mandate defaults (vault constructor)
# Units: quote raw (USDT 6 dp on mainnet; test USDT 6 dp on testnet).
DEFAULT_MANDATE = {
    "maxNotional": 20_000000,       # $20 per position
    "maxDailyLoss": 10_000000,      # $10 per UTC day
    "maxDrawdownBps": 1000,         # 10% NAV drawdown freezes the vault
    "maxStopBps": 1200,             # stop at most 12% from entry
    "minRewardRiskBps": 150,        # target at least 1.5x the stop distance
    "cooldownSeconds": 300,         # 5 min between opens
    "maxHorizonSeconds": 12 * 3600, # 12 h max hold
    "maxSpotDevBps": 100,           # spot within 1% of 5-min TWAP
    "exitSlippageBps": 120,         # 1.2% max slippage on exit
}

# ---------------------------------------------------------------- strategy
STRATEGY = {
    "loop_seconds": 30,
    "min_score": 60,            # open only at score >= 60
    "max_open_positions": 2,
    "weights": {                # score 0..100
        "premium": 40,          # pool price vs CEX fair value (mean reversion)
        "momentum_1h": 25,
        "momentum_4h": 15,
        "activity": 10,         # recent swaps: a dead pool cannot be exited
        "volatility": 10,       # regime: wide range needs wide targets
    },
    "confidence_cap_bps": 9000,
    "confidence_floor_bps": 5000,
    "chainlink_max_dev_bps": 300,  # refuse to open if pool >3% from fair value
    "cex": {
        "gateio_pairs": {"WETH": "ETH_USDT", "WBTC": "BTC_USDT", "WHSK": "HSK_USDT"},
        "coingecko_ids": {"WETH": "ethereum", "WBTC": "bitcoin", "WHSK": "hashkey-ecopoints"},
    },
}

# ---------------------------------------------------------------- UI
UI_HOST = "127.0.0.1"
UI_PORT = 8787
STATE_FILE = "state.json"
