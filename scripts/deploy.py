"""Arunika — deploy the vault to HSK testnet (chain 133).

TESTNET ONLY. Uses OWNER_PRIVATE_KEY from agent/.env (the deployer becomes the
vault owner). Requires:
  1. npm run compile            (build/ArunikaVault.json)
  2. python3 scripts/seed_pool.py   (agent/testnet_pool.json with test tokens + pool)
  3. tHSK in the owner wallet (faucet: https://faucet.hskchain.net/faucet)

Deploys the vault, registers the demo pool, approves + deposits test USDT.
Writes deployments/testnet.json and prints the VAULT_ADDRESS for agent/.env.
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
    ap.add_argument("--fund", type=float, default=100.0, help="test USDT to deposit")
    ap.add_argument("--agent", default="", help="agent address (default: from AGENT_PRIVATE_KEY)")
    ap.add_argument("--vault", default="", help="reuse an already-deployed vault address (skip deployment)")
    args = ap.parse_args()

    from web3 import Web3
    from eth_account import Account

    env = load_env()
    owner_key = env.get("OWNER_PRIVATE_KEY", "")
    if not owner_key:
        raise SystemExit("OWNER_PRIVATE_KEY missing in agent/.env — add the deployer key (testnet only)")
    owner = Account.from_key(owner_key)
    agent_addr = args.agent
    if not agent_addr and env.get("AGENT_PRIVATE_KEY"):
        agent_addr = Account.from_key(env["AGENT_PRIVATE_KEY"]).address
    if not agent_addr:
        agent_addr = owner.address
        print("WARN: no agent key configured; agent = owner (set AGENT_PRIVATE_KEY for separation)")

    net = C.NETWORKS[args.network]
    w3 = Web3(Web3.HTTPProvider(net["rpc"], request_kwargs={"headers": {"Content-Type": "application/json",
        "User-Agent":
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"}}))
    assert w3.eth.chain_id == net["chain_id"], f"wrong chain: {w3.eth.chain_id}"
    print(f"chain {w3.eth.chain_id} OK, owner {owner.address}, balance "
          f"{w3.eth.get_balance(owner.address) / 1e18:.4f} HSK")

    build = os.path.join(ROOT, "build", "ArunikaVault.json")
    if not os.path.exists(build):
        raise SystemExit("build/ArunikaVault.json missing — run: npm run compile")
    artifact = json.load(open(build))

    tp_path = os.path.join(ROOT, "agent", C.TESTNET_POOL_FILE)
    if not os.path.exists(tp_path):
        raise SystemExit("agent/testnet_pool.json missing — run: python3 scripts/seed_pool.py")
    tp = json.load(open(tp_path))
    quote = tp["tokens"]["USDT"]
    print(f"quote (test USDT): {quote}")
    print(f"demo pool: {tp['pool']} ({tp['base']}/{tp['quote']}, fee {tp['fee']})")

    vault = w3.eth.contract(abi=artifact["abi"], bytecode=artifact["bytecode"])
    m = C.DEFAULT_MANDATE
    mandate = (m["maxNotional"], m["maxDailyLoss"], m["maxDrawdownBps"], m["maxStopBps"],
               m["minRewardRiskBps"], m["cooldownSeconds"], m["maxHorizonSeconds"],
               m["maxSpotDevBps"], m["exitSlippageBps"])

    def send(fn):
        tx = fn.build_transaction({"from": owner.address,
                                   "nonce": w3.eth.get_transaction_count(owner.address),
                                   "gasPrice": w3.eth.gas_price})
        tx["gas"] = int(w3.eth.estimate_gas(tx) * 1.2)
        signed = owner.sign_transaction(tx)
        h = w3.eth.send_raw_transaction(signed.raw_transaction)
        return w3.eth.wait_for_transaction_receipt(h, timeout=180)

    if args.vault:
        vault_addr = Web3.to_checksum_address(args.vault)
        print(f"reusing vault: {vault_addr}")
    else:
        print("deploying ArunikaVault...")
        receipt = send(vault.constructor(quote, agent_addr, mandate))
        vault_addr = receipt.contractAddress
        print(f"vault deployed: {vault_addr} (tx {receipt.transactionHash.hex()})")
    v = w3.eth.contract(address=vault_addr, abi=artifact["abi"])

    print("registering demo pool...")
    base = tp["tokens"][tp["base"]]
    r = send(v.functions.registerPool(
        tp["pool"], base, tp["fee"],
        C.TOKENS[tp["base"]]["decimals"], C.TOKENS[tp["quote"]]["decimals"]))
    print(f"pool registered (tx {r.transactionHash.hex()})")

    fund_raw = int(args.fund * 1e6)
    if fund_raw > 0:
        erc20_abi = json.loads("""[{"name":"approve","type":"function","inputs":[
        {"name":"spender","type":"address"},{"name":"amount","type":"uint256"}],"outputs":[{"name":"","type":"bool"}]},
        {"name":"balanceOf","type":"function","inputs":[{"name":"a","type":"address"}],"outputs":[{"name":"","type":"uint256"}]}]""")
        token = w3.eth.contract(address=quote, abi=erc20_abi)
        bal = token.functions.balanceOf(owner.address).call()
        print(f"owner test USDT balance: {bal / 1e6:.2f}")
        if bal < fund_raw:
            raise SystemExit(f"not enough test USDT (need {args.fund}, have {bal/1e6:.2f})")
        print(f"approving + depositing {args.fund} test USDT...")
        send(token.functions.approve(vault_addr, fund_raw))
        r = send(v.functions.deposit(fund_raw))
        print(f"deposited (tx {r.transactionHash.hex()})")

    os.makedirs(os.path.join(ROOT, "deployments"), exist_ok=True)
    record = {"network": args.network, "chain_id": net["chain_id"], "vault": vault_addr,
              "owner": owner.address, "agent": agent_addr,
              "quote": quote, "pool": tp, "mandate": m}
    with open(os.path.join(ROOT, "deployments", "testnet.json"), "w") as f:
        json.dump(record, f, indent=2)
    # Full ABI for the agent.
    with open(os.path.join(ROOT, "agent", "vault_abi.json"), "w") as f:
        json.dump(artifact["abi"], f, indent=2)
    print("\nDONE. Add to agent/.env:")
    print(f"VAULT_ADDRESS={vault_addr}")
    print(f"OWNER_ADDRESS={owner.address}")


if __name__ == "__main__":
    main()
