"""Arunika — grow a testnet pool's observation cardinality + write a fresh
observation with a tiny swap, so the agent's TWAP (observe) starts working.

A freshly created Uniswap V3 pool has observation cardinality 1: only the
initialize observation exists, so observe() cannot compute a TWAP and the
agent passes every cycle ("missing twap/spot/fair value"). This script:
  1. calls increaseObservationCardinalityNext(16) on the pool (permissionless),
  2. swaps a tiny amount (default 1 test USDT -> WETH) through the testnet
     router, which writes the second observation,
  3. verifies cardinality >= 2 and that a 60s TWAP now reads.

TESTNET ONLY. Uses OWNER_PRIVATE_KEY from agent/.env.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from agent import config as C  # noqa: E402


def load_env():
    env = {}
    path = os.path.join(ROOT, "agent", ".env")
    if os.path.exists(path):
        for line in open(path):
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    return env


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--network", default="testnet", choices=["testnet"])
    ap.add_argument("--amount", type=float, default=1.0, help="test USDT to swap")
    ap.add_argument("--cardinality", type=int, default=16)
    args = ap.parse_args()

    from web3 import Web3
    from eth_account import Account

    env = load_env()
    owner_key = env.get("OWNER_PRIVATE_KEY", "")
    if not owner_key:
        raise SystemExit("OWNER_PRIVATE_KEY missing in agent/.env (testnet only)")
    owner = Account.from_key(owner_key)
    net = C.NETWORKS[args.network]
    w3 = Web3(Web3.HTTPProvider(net["rpc"], request_kwargs={"headers": {"Content-Type": "application/json",
        "User-Agent":
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"}}))
    assert w3.eth.chain_id == net["chain_id"]

    tp = json.load(open(os.path.join(ROOT, "agent", C.TESTNET_POOL_FILE)))
    pool_addr = tp["pool"]
    usdt = tp["tokens"]["USDT"]
    weth = tp["tokens"]["WETH"]

    def load_artifact(name):
        return json.load(open(os.path.join(ROOT, "build", name + ".json")))

    def send(fn):
        tx = fn.build_transaction({"from": owner.address,
                                   "nonce": w3.eth.get_transaction_count(owner.address),
                                   "gasPrice": w3.eth.gas_price})
        tx["gas"] = int(w3.eth.estimate_gas(tx) * 1.2)
        signed = owner.sign_transaction(tx)
        h = w3.eth.send_raw_transaction(signed.raw_transaction)
        return w3.eth.wait_for_transaction_receipt(h, timeout=180)

    pool_abi = json.loads("""[{"name":"increaseObservationCardinalityNext","type":"function","inputs":[{"name":"observationCardinalityNext","type":"uint16"}],"outputs":[],"stateMutability":"nonpayable"},
    {"name":"slot0","type":"function","inputs":[],"outputs":[{"name":"sqrtPriceX96","type":"uint160"},{"name":"tick","type":"int24"},{"name":"observationIndex","type":"uint16"},{"name":"observationCardinality","type":"uint16"},{"name":"observationCardinalityNext","type":"uint16"},{"name":"feeProtocol","type":"uint8"},{"name":"unlocked","type":"bool"}],"stateMutability":"view"},
    {"name":"observe","type":"function","inputs":[{"name":"secondsAgos","type":"uint32[]"}],"outputs":[{"name":"tickCumulatives","type":"int56[]"},{"name":"secondsPerLiquidityCumulativeX128s","type":"uint160[]"}],"stateMutability":"view"}]""")
    pool = w3.eth.contract(address=pool_addr, abi=pool_abi)
    slot = pool.functions.slot0().call()
    print(f"cardinality before: {slot[3]} (next: {slot[4]})")
    if slot[4] < args.cardinality:
        r = send(pool.functions.increaseObservationCardinalityNext(args.cardinality))
        print(f"cardinality grown -> {args.cardinality} (tx {r.transactionHash.hex()})")
    else:
        print("cardinality already sufficient")

    # Tiny swap USDT -> WETH to write a fresh observation. The swap goes
    # through SwapProbe (direct pool.swap) because HSK's SwapRouter02 reverts
    # every swap on-chain (verified 29 Nov 2026).
    erc20_abi = json.loads("""[{"name":"approve","type":"function","inputs":[{"name":"spender","type":"address"},{"name":"amount","type":"uint256"}],"outputs":[{"name":"","type":"bool"}]},
    {"name":"balanceOf","type":"function","inputs":[{"name":"a","type":"address"}],"outputs":[{"name":"","type":"uint256"}]}]""")
    probe_addr = "0xEe93D26329Cd772603675B132E8A0bEed5DAd77F"  # deployed 29 Nov 2026
    probe = w3.eth.contract(address=probe_addr, abi=load_artifact("SwapProbe")["abi"])
    amt = int(args.amount * 10 ** 6)
    token = w3.eth.contract(address=usdt, abi=erc20_abi)
    send(token.functions.approve(probe_addr, amt))
    MAX_SQRT = 1461446703485210103287273052203988822378723970342
    r = send(probe.functions.probe(pool_addr, usdt, False, amt, MAX_SQRT - 1))
    print(f"swapped {args.amount} test USDT -> WETH via probe (tx {r.transactionHash.hex()})")

    slot = pool.functions.slot0().call()
    print(f"cardinality after: {slot[3]}, observationIndex: {slot[2]}, tick: {slot[1]}")
    # Verify TWAP reads now (60s window; pool is older than that).
    from agent.rpc import RpcClient
    from agent import prices as P
    reader = P.PoolReader(RpcClient(net["rpc"]))
    try:
        print("twap60:", reader.twap(pool_addr, 60))
        print("snapshot:", reader.snapshot(pool_addr, "WETH", "USDT"))
    except Exception as e:
        print("TWAP still failing:", str(e)[:200])


if __name__ == "__main__":
    main()
