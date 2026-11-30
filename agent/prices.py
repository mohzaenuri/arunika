"""Arunika — market data: pool reads (slot0 / TWAP / liquidity) + CEX fair value.

All pool reads are plain eth_call against the public HSK RPC (verified working
27 Nov 2026). TWAP uses the pool's own oracle: observe([300, 0]) -> mean tick.
"""
from __future__ import annotations

import json
import math
import time
import urllib.request

from .config import TOKENS, CHAINLINK_FEEDS
from .rpc import BROWSER_UA, RpcError

# Function selectors (Uniswap V3 pool)
SEL_SLOT0 = "0x3850c7bd"
SEL_OBSERVE = "0x883bdbfd"   # observe(uint32[]) — was "0x88317357" (wrong
# selector: every observe call hit a missing function and reverted with no
# data, so TWAP always failed on every pool. Fixed 29 Nov 2026 after
# verifying against the pool's own dispatcher + keccak.
SEL_LIQUIDITY = "0x1a686502"
SEL_TOKEN0 = "0x0dfe1681"
SEL_TOKEN1 = "0xd21220a7"
SEL_LATEST_ANSWER = "0x50d25bcd"  # Chainlink AggregatorV3Interface.latestAnswer()


def _u256(n: int) -> str:
    return format(n, "064x")


def _encode_observe(seconds_agos) -> str:
    # observe(uint32[]): offset + length + values.
    # NOTE (29 Nov 2026): SEL_OBSERVE already carries the "0x" prefix — do
    # NOT prepend another one. "0x0x..." makes the RPC reject the call with
    # -32602 Invalid params, so TWAP always failed and the agent passed
    # every cycle ("missing twap/spot/fair value").
    data = SEL_OBSERVE + _u256(0x20) + _u256(len(seconds_agos))
    for s in seconds_agos:
        data += _u256(s)
    return data


def _decode_int56_array(raw: str):
    """Decode the first return array (int56[]) of observe()."""
    if not raw or raw == "0x":
        raise RpcError("empty observe result")
    b = bytes.fromhex(raw[2:])
    # layout: offset0 (32) | offset1 (32) | len0 (32) | values... | len1 | values...
    off0 = int.from_bytes(b[0:32], "big")
    n0 = int.from_bytes(b[off0:off0 + 32], "big")
    vals = []
    for i in range(n0):
        v = int.from_bytes(b[off0 + 32 + i * 32: off0 + 64 + i * 32], "big", signed=True)
        vals.append(v)
    return vals


def tick_to_price(tick: int, dec0: int, dec1: int, invert: bool = False) -> float:
    """Human price (quote per base) from a Uniswap V3 tick.
    dec0/dec1 are the POOL's token0/token1 decimals. invert=True when the base
    token is token1 (possible on testnet pools with random addresses)."""
    raw = 1.0001 ** tick
    if invert:
        return (1 / raw) * (10 ** (dec1 - dec0))
    return raw * (10 ** (dec0 - dec1))


def sqrt_price_to_price(sqrt_p: int, dec0: int, dec1: int, invert: bool = False) -> float:
    """Human price (quote per base) from slot0 sqrtPriceX96."""
    raw = (sqrt_p ** 2) / (2 ** 192)
    if invert:
        return (1 / raw) * (10 ** (dec1 - dec0)) if raw else 0.0
    return raw * (10 ** (dec0 - dec1))


class PoolReader:
    def __init__(self, rpc, token_addresses: dict | None = None):
        self.rpc = rpc
        # Symbol -> address. Defaults to mainnet tokens; testnet passes the
        # deployed test-token addresses from testnet_pool.json (same decimals).
        self.token_addresses = token_addresses or {
            sym: info["address"] for sym, info in TOKENS.items()}

    def slot0(self, pool: str) -> dict:
        raw = self.rpc.eth_call(pool, SEL_SLOT0)
        if not raw:
            raise RpcError(f"slot0 empty for {pool}")
        b = bytes.fromhex(raw[2:])
        sqrt_p = int.from_bytes(b[0:32], "big")
        tick = int.from_bytes(b[32:64], "big", signed=True)
        cardinality = int.from_bytes(b[96:128], "big")
        return {"sqrtPriceX96": sqrt_p, "tick": tick, "cardinality": cardinality}

    def twap(self, pool: str, seconds_ago: int = 300) -> dict:
        """5-minute TWAP as a mean tick + price. Raises if the pool has no observations."""
        slot = self.slot0(pool)
        if slot["cardinality"] <= 1:
            raise RpcError(f"pool {pool} has cardinality {slot['cardinality']}: no TWAP")
        raw = self.rpc.eth_call(pool, _encode_observe([seconds_ago, 0]))
        ticks = _decode_int56_array(raw)
        if len(ticks) < 2:
            raise RpcError(f"observe returned {len(ticks)} ticks")
        diff = ticks[1] - ticks[0]
        mean_tick = diff // seconds_ago
        if diff < 0 and diff % seconds_ago != 0:
            mean_tick -= 1  # round toward -infinity (Uniswap OracleLibrary)
        return {"meanTick": mean_tick, "secondsAgo": seconds_ago}

    def liquidity(self, pool: str) -> int:
        raw = self.rpc.eth_call(pool, SEL_LIQUIDITY)
        return int(raw, 16) if raw else 0

    def tokens(self, pool: str) -> tuple:
        t0 = self.rpc.eth_call(pool, SEL_TOKEN0)
        t1 = self.rpc.eth_call(pool, SEL_TOKEN1)
        return ("0x" + t0[-40:], "0x" + t1[-40:])

    def snapshot(self, pool: str, base: str, quote: str) -> dict:
        """One dict with everything the signal engine needs for a pool.
        Token ordering is read from the pool itself: on mainnet the base is
        always token0, on testnet (random addresses) it may be token1."""
        t0, t1 = self.tokens(pool)
        base_is_t0 = t0.lower() == self.token_addresses[base].lower()
        dec0 = TOKENS[base if base_is_t0 else quote]["decimals"]
        dec1 = TOKENS[quote if base_is_t0 else base]["decimals"]
        invert = not base_is_t0
        slot = self.slot0(pool)
        spot = sqrt_price_to_price(slot["sqrtPriceX96"], dec0, dec1, invert)
        out = {
            "pool": pool, "base": base, "quote": quote,
            "spot": spot, "tick": slot["tick"],
            "cardinality": slot["cardinality"],
            "liquidity": self.liquidity(pool),
            "twap": None, "twap_tick": None,
        }
        try:
            tw = self.twap(pool)
            out["twap"] = tick_to_price(tw["meanTick"], dec0, dec1, invert)
            out["twap_tick"] = tw["meanTick"]
        except RpcError:
            out["twap"] = None  # caller must treat as "no trade"
        return out


# ---------------------------------------------------------------- CEX fair value
def _http_get_json(url: str, timeout: int = 15):
    req = urllib.request.Request(url, headers={"User-Agent": BROWSER_UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


def gateio_price(pair: str):
    """Gate.io public ticker, no key. Returns float USD price or None."""
    try:
        data = _http_get_json(f"https://api.gateio.ws/api/v4/spot/tickers?currency_pair={pair}")
        if data and data[0].get("last"):
            return float(data[0]["last"])
    except Exception:
        return None
    return None


def coingecko_price(coin_id: str):
    try:
        data = _http_get_json(
            f"https://api.coingecko.com/api/v3/simple/price?ids={coin_id}&vs_currencies=usd"
        )
        return float(data[coin_id]["usd"])
    except Exception:
        return None


def fair_value(base: str, gateio_pair: str, coingecko_id: str):
    """CEX fair value with fallback. Returns (price, source) or (None, None)."""
    p = gateio_price(gateio_pair)
    if p:
        return p, "gateio"
    p = coingecko_price(coingecko_id)
    if p:
        return p, "coingecko"
    return None, None


def chainlink_price(rpc, feed: str):
    """Latest Chainlink answer (8 dp for USD feeds). None if unconfigured/fails."""
    addr = CHAINLINK_FEEDS.get(feed)
    if not addr:
        return None
    try:
        raw = rpc.eth_call(addr, SEL_LATEST_ANSWER)
        return int(raw, 16) / 1e8
    except Exception:
        return None
