"""Arunika — seed the testnet demo pool (chain 133).

Deploys test USDT (6 dp) + test WETH (18 dp), deploys PoolSeeder, creates a pool
on the testnet HSKSwap factory, initializes it at --price, raises the observation
cardinality (TWAP needs it), and seeds liquidity. Writes agent/testnet_pool.json.

Test tokens use the SAME decimals as mainnet (USDT 6, WETH 18) so the agent's
price math works unchanged. The pool's token0/token1 order depends on the deployed
addresses — the vault + agent both read the order from the pool itself.

Needs OWNER_PRIVATE_KEY in agent/.env + tHSK for gas (faucet).
"""
from __future__ import annotations

import argparse
import json
import math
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


def sqrt_price_x96(price: float, dec0: int, dec1: int) -> int:
    """sqrtPriceX96 for a human price (token1 per token0)."""
    price_raw = price * (10 ** (dec1 - dec0))
    return int(math.sqrt(price_raw) * (2 ** 96))


def tick_for_price(price: float, dec0: int, dec1: int) -> int:
    price_raw = price * (10 ** (dec1 - dec0))
    return int(math.log(price_raw) / math.log(1.0001))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--network", default="testnet", choices=["testnet"])
    ap.add_argument("--price", type=float, default=1700.0,
                    help="initial test WETH price in test USDT")
    ap.add_argument("--liquidity", type=int, default=10 ** 15)
    ap.add_argument("--range-ticks", type=int, default=1200,
                    help="half-width of the seeded tick range")
    args = ap.parse_args()

    from web3 import Web3
    from eth_account import Account

    env = load_env()
    owner_key = env.get("OWNER_PRIVATE_KEY", "")
    if not owner_key:
        raise SystemExit("OWNER_PRIVATE_KEY missing in agent/.env (testnet deployer key)")
    owner = Account.from_key(owner_key)
    net = C.NETWORKS[args.network]
    w3 = Web3(Web3.HTTPProvider(net["rpc"], request_kwargs={"headers": {"Content-Type": "application/json",
        "User-Agent":
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"}}))
    assert w3.eth.chain_id == net["chain_id"]

    def load_artifact(name):
        p = os.path.join(ROOT, "build", name + ".json")
        if not os.path.exists(p):
            raise SystemExit(f"build/{name}.json missing — run: npm run compile")
        return json.load(open(p))

    def send(fn):
        tx = fn.build_transaction({"from": owner.address,
                                   "nonce": w3.eth.get_transaction_count(owner.address),
                                   "gasPrice": w3.eth.gas_price})
        tx["gas"] = int(w3.eth.estimate_gas(tx) * 1.2)
        signed = owner.sign_transaction(tx)
        h = w3.eth.send_raw_transaction(signed.raw_transaction)
        return w3.eth.wait_for_transaction_receipt(h, timeout=180)

    def deploy(artifact, *a):
        c = w3.eth.contract(abi=artifact["abi"], bytecode=artifact["bytecode"])
        return send(c.constructor(*a)).contractAddress

    print("deploying test tokens...")
    tt = load_artifact("TestToken")
    usdt = deploy(tt, "Test USDT", "TUSDT", 6, 1_000_000 * 10 ** 6, owner.address)
    weth = deploy(tt, "Test WETH", "TWETH", 18, 10_000 * 10 ** 18, owner.address)
    print(f"  test USDT: {usdt}\n  test WETH: {weth}")

    print("deploying PoolSeeder...")
    seeder_art = load_artifact("PoolSeeder")
    seeder = deploy(seeder_art, net["factory"])
    print(f"  seeder: {seeder}")
    seeder_c = w3.eth.contract(address=seeder, abi=seeder_art["abi"])

    # Price math: token0/token1 order is decided by the factory at createPool.
    # Compute the tick from the price assuming WETH is token0; if the deployed
    # addresses sort the other way, the seed call uses the inverted price.
    t0_is_weth = int(weth, 16) < int(usdt, 16)
    if t0_is_weth:
        sqrt_p = sqrt_price_x96(args.price, 18, 6)
        tick = tick_for_price(args.price, 18, 6)
    else:
        sqrt_p = sqrt_price_x96(1 / args.price, 6, 18)
        tick = tick_for_price(1 / args.price, 6, 18)
    spacing = 60  # fee 3000
    tick_lo = ((tick - args.range_ticks) // spacing) * spacing
    tick_hi = ((tick + args.range_ticks) // spacing) * spacing
    print(f"  initial tick {tick}, range [{tick_lo}, {tick_hi}], sqrtPriceX96 {sqrt_p}")

    erc20_abi = json.loads("""[{"name":"approve","type":"function","inputs":[
    {"name":"spender","type":"address"},{"name":"amount","type":"uint256"}],"outputs":[{"name":"","type":"bool"}]}]""")
    amt_usdt = 100_000 * 10 ** 6
    amt_weth = 60 * 10 ** 18
    for token, amt in ((usdt, amt_usdt), (weth, amt_weth)):
        send(w3.eth.contract(address=token, abi=erc20_abi).functions.approve(seeder, amt))

    liquidity = args.liquidity
    pool = None
    for attempt in range(4):
        print(f"seeding pool (liquidity {liquidity}, attempt {attempt + 1})...")
        try:
            fn = seeder_c.functions.seed(usdt, weth, 3000, sqrt_p, tick_lo, tick_hi,
                                         liquidity, amt_usdt, amt_weth)
            # Preflight: a static call surfaces a revert reason before spending gas.
            fn.call({"from": owner.address})
            receipt = send(fn)
            pool = seeder_c.events.Seeded().process_receipt(receipt)[0]["args"]["pool"]
            print(f"  pool: {pool} (tx {receipt.transactionHash.hex()})")
            break
        except Exception as e:
            print(f"  seed failed: {str(e)[:300]}")
            liquidity //= 10
    if pool is None:
        raise SystemExit("seeding failed after retries — check token balances / amounts")

    record = {"pool": pool, "base": "WETH", "quote": "USDT", "fee": 3000,
              "price": args.price, "seeder": seeder,
              "tokens": {"USDT": usdt, "WETH": weth},
              "tickLower": tick_lo, "tickUpper": tick_hi}
    with open(os.path.join(ROOT, "agent", C.TESTNET_POOL_FILE), "w") as f:
        json.dump(record, f, indent=2)
    print(f"\nDONE. Wrote agent/{C.TESTNET_POOL_FILE}. Next: python3 scripts/deploy.py")


if __name__ == "__main__":
    main()
