"""Arunika — vault client (web3.py). Loads the full ABI from agent/vault_abi.json
(written by scripts/deploy.py after compiling); falls back to a minimal ABI with
just the functions the agent calls.
"""
from __future__ import annotations

import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))

# Minimal ABI: only what the agent calls. The deploy script writes the full ABI.
MINIMAL_ABI = json.loads("""[
{"name":"openPosition","type":"function","stateMutability":"nonpayable","inputs":[
 {"name":"pool","type":"address"},{"name":"targetX18","type":"uint256"},
 {"name":"stopX18","type":"uint256"},{"name":"expiry","type":"uint256"},
 {"name":"confidenceBps","type":"uint256"},{"name":"amountIn","type":"uint256"},
 {"name":"amountOutMinimum","type":"uint256"}],"outputs":[{"name":"id","type":"uint256"}]},
{"name":"closePosition","type":"function","stateMutability":"nonpayable","inputs":[
 {"name":"id","type":"uint256"}],"outputs":[]},
{"name":"tightenStop","type":"function","stateMutability":"nonpayable","inputs":[
 {"name":"id","type":"uint256"},{"name":"newStopX18","type":"uint256"}],"outputs":[]},
{"name":"retract","type":"function","stateMutability":"nonpayable","inputs":[
 {"name":"id","type":"uint256"}],"outputs":[]},
{"name":"positions","type":"function","stateMutability":"view","inputs":[
 {"name":"","type":"uint256"}],"outputs":[
 {"name":"pool","type":"address"},{"name":"base","type":"address"},
 {"name":"entryX18","type":"uint256"},{"name":"targetX18","type":"uint256"},
 {"name":"stopX18","type":"uint256"},{"name":"expiry","type":"uint256"},
 {"name":"notional","type":"uint256"},{"name":"baseAmount","type":"uint256"},
 {"name":"confidenceBps","type":"uint256"},{"name":"status","type":"uint8"},
 {"name":"openedAt","type":"uint256"}]},
{"name":"positionCount","type":"function","stateMutability":"view","inputs":[],"outputs":[{"name":"","type":"uint256"}]},
{"name":"mandate","type":"function","stateMutability":"view","inputs":[],"outputs":[
 {"name":"maxNotional","type":"uint256"},{"name":"maxDailyLoss","type":"uint256"},
 {"name":"maxDrawdownBps","type":"uint256"},{"name":"maxStopBps","type":"uint256"},
 {"name":"minRewardRiskBps","type":"uint256"},{"name":"cooldownSeconds","type":"uint256"},
 {"name":"maxHorizonSeconds","type":"uint256"},{"name":"maxSpotDevBps","type":"uint256"},
 {"name":"exitSlippageBps","type":"uint256"}]},
{"name":"pools","type":"function","stateMutability":"view","inputs":[
 {"name":"","type":"address"}],"outputs":[
 {"name":"allowed","type":"bool"},{"name":"base","type":"address"},
 {"name":"fee","type":"uint24"},{"name":"baseDecimals","type":"uint8"},
 {"name":"quoteDecimals","type":"uint8"},{"name":"baseIsToken0","type":"bool"}]},
{"name":"openPositionByPool","type":"function","stateMutability":"view","inputs":[
 {"name":"","type":"address"}],"outputs":[{"name":"","type":"uint256"}]},
{"name":"nav","type":"function","stateMutability":"view","inputs":[],"outputs":[{"name":"","type":"uint256"}]},
{"name":"freeBalance","type":"function","stateMutability":"view","inputs":[],"outputs":[{"name":"","type":"uint256"}]},
{"name":"dailyLoss","type":"function","stateMutability":"view","inputs":[],"outputs":[{"name":"","type":"uint256"}]},
{"name":"highWaterMark","type":"function","stateMutability":"view","inputs":[],"outputs":[{"name":"","type":"uint256"}]},
{"name":"lastOpenAt","type":"function","stateMutability":"view","inputs":[],"outputs":[{"name":"","type":"uint256"}]},
{"name":"paused","type":"function","stateMutability":"view","inputs":[],"outputs":[{"name":"","type":"bool"}]},
{"name":"frozen","type":"function","stateMutability":"view","inputs":[],"outputs":[{"name":"","type":"bool"}]},
{"name":"owner","type":"function","stateMutability":"view","inputs":[],"outputs":[{"name":"","type":"address"}]},
{"name":"agent","type":"function","stateMutability":"view","inputs":[],"outputs":[{"name":"","type":"address"}]}
]""")

STATUS_NAMES = ["OPEN", "CLOSED_TARGET", "CLOSED_STOP", "CLOSED_EXPIRY", "RETRACTED", "REVOKED"]

MANDATE_FIELDS = ["maxNotional", "maxDailyLoss", "maxDrawdownBps", "maxStopBps",
                  "minRewardRiskBps", "cooldownSeconds", "maxHorizonSeconds",
                  "maxSpotDevBps", "exitSlippageBps"]

POSITION_FIELDS = ["pool", "base", "entryX18", "targetX18", "stopX18", "expiry",
                   "notional", "baseAmount", "confidenceBps", "status", "openedAt"]


def load_abi():
    path = os.path.join(HERE, "vault_abi.json")
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    return MINIMAL_ABI


class Vault:
    def __init__(self, w3, address: str):
        self.w3 = w3
        self.contract = w3.eth.contract(address=address, abi=load_abi())
        self.address = address

    # ---- views ----
    def mandate(self) -> dict:
        vals = self.contract.functions.mandate().call()
        return dict(zip(MANDATE_FIELDS, vals))

    def position(self, pid: int) -> dict:
        vals = self.contract.functions.positions(pid).call()
        d = dict(zip(POSITION_FIELDS, vals))
        d["status_name"] = STATUS_NAMES[d["status"]]
        return d

    def position_count(self) -> int:
        return self.contract.functions.positionCount().call()

    def open_positions(self) -> list[dict]:
        out = []
        for i in range(self.position_count()):
            p = self.position(i)
            if p["status"] == 0:
                p["id"] = i
                out.append(p)
        return out

    def pool_info(self, pool: str) -> dict:
        allowed, base, fee, bdec, qdec, base_is_t0 = self.contract.functions.pools(pool).call()
        return {"allowed": allowed, "base": base, "fee": fee,
                "baseDecimals": bdec, "quoteDecimals": qdec,
                "baseIsToken0": base_is_t0}

    def open_on_pool(self, pool: str) -> int:
        return self.contract.functions.openPositionByPool(pool).call()

    def nav(self) -> int:
        return self.contract.functions.nav().call()

    def free_balance(self) -> int:
        return self.contract.functions.freeBalance().call()

    def daily_loss(self) -> int:
        return self.contract.functions.dailyLoss().call()

    def high_water_mark(self) -> int:
        return self.contract.functions.highWaterMark().call()

    def last_open_at(self) -> int:
        return self.contract.functions.lastOpenAt().call()

    def paused(self) -> bool:
        return self.contract.functions.paused().call()

    def frozen(self) -> bool:
        return self.contract.functions.frozen().call()

    # ---- writes (agent key) ----
    def open_position(self, account, pool, target_x18, stop_x18, expiry,
                      confidence_bps, amount_in, amount_out_min):
        fn = self.contract.functions.openPosition(
            pool, target_x18, stop_x18, expiry, confidence_bps, amount_in, amount_out_min)
        return self._send(account, fn)

    def close_position(self, account, pid: int):
        return self._send(account, self.contract.functions.closePosition(pid))

    def tighten_stop(self, account, pid: int, new_stop_x18: int):
        return self._send(account, self.contract.functions.tightenStop(pid, new_stop_x18))

    def retract(self, account, pid: int):
        return self._send(account, self.contract.functions.retract(pid))

    def _send(self, account, fn):
        tx = fn.build_transaction({
            "from": account.address,
            "nonce": self.w3.eth.get_transaction_count(account.address),
            "gasPrice": self.w3.eth.gas_price,
        })
        tx["gas"] = int(self.w3.eth.estimate_gas(tx) * 1.2)
        signed = account.sign_transaction(tx)
        tx_hash = self.w3.eth.send_raw_transaction(signed.raw_transaction)
        return self.w3.eth.wait_for_transaction_receipt(tx_hash, timeout=120)
