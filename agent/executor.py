"""Arunika — execution: turn a scored signal into a vault openPosition call.

The vault enforces everything on-chain; this module only computes the call
parameters (target/stop in X18, amountOutMinimum from the spot quote) and signs.
"""
from __future__ import annotations

import time

X18 = 10 ** 18


def price_to_x18(price: float) -> int:
    return int(price * X18)


def x18_to_price(x: int) -> float:
    return x / X18


def quote_out_minimum(amount_in: int, spot: float, base_decimals: int,
                      quote_decimals: int, slippage_bps: int = 100) -> int:
    """Expected base out (raw) for amountIn quote (raw), minus slippage."""
    quote_human = amount_in / (10 ** quote_decimals)
    base_human = quote_human / spot if spot > 0 else 0
    base_raw = int(base_human * (10 ** base_decimals))
    return base_raw * (10000 - slippage_bps) // 10000


class Executor:
    def __init__(self, vault, account):
        self.vault = vault
        self.account = account

    def open_long(self, pool: str, target: float, stop: float, expiry: int,
                  confidence_bps: int, amount_in: int, spot: float,
                  base_decimals: int, quote_decimals: int):
        min_out = quote_out_minimum(amount_in, spot, base_decimals,
                                    quote_decimals, slippage_bps=100)
        return self.vault.open_position(
            self.account, pool,
            price_to_x18(target), price_to_x18(stop), expiry,
            confidence_bps, amount_in, min_out,
        )

    def close(self, pid: int):
        return self.vault.close_position(self.account, pid)

    def retract(self, pid: int):
        return self.vault.retract(self.account, pid)

    def tighten_stop(self, pid: int, new_stop: float):
        return self.vault.tighten_stop(self.account, pid, price_to_x18(new_stop))
