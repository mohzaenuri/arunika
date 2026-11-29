"""Arunika — owner helper: pause/unpause/unfreeze/withdraw/amend/register.

Owner-only vault calls the agent key cannot make. Uses OWNER_PRIVATE_KEY.
Usage:
  python3 scripts/owner.py --action pause
  python3 scripts/owner.py --action unfreeze
  python3 scripts/owner.py --action withdraw --amount 50
  python3 scripts/owner.py --action amend --max-notional 10000000 --max-daily-loss 5000000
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
    ap.add_argument("--network", default="testnet", choices=["testnet", "mainnet"])
    ap.add_argument("--action", required=True,
                    choices=["pause", "unpause", "unfreeze", "withdraw", "amend",
                             "register", "set-agent"])
    ap.add_argument("--amount", type=float, default=0.0, help="USDT for withdraw")
    ap.add_argument("--max-notional", type=int, default=None)
    ap.add_argument("--max-daily-loss", type=int, default=None)
    ap.add_argument("--max-drawdown-bps", type=int, default=None)
    ap.add_argument("--max-stop-bps", type=int, default=None)
    ap.add_argument("--min-reward-risk-bps", type=int, default=None)
    ap.add_argument("--pool", default="")
    ap.add_argument("--agent", default="")
    args = ap.parse_args()

    from web3 import Web3
    from eth_account import Account

    env = load_env()
    owner = Account.from_key(env["OWNER_PRIVATE_KEY"])
    vault_addr = env.get("VAULT_ADDRESS", "")
    if not vault_addr:
        raise SystemExit("VAULT_ADDRESS missing in agent/.env")
    net = C.NETWORKS[args.network]
    w3 = Web3(Web3.HTTPProvider(net["rpc"], request_kwargs={"headers": {"User-Agent":
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"}}))
    abi_path = os.path.join(ROOT, "agent", "vault_abi.json")
    abi = json.load(open(abi_path)) if os.path.exists(abi_path) else json.load(
        open(os.path.join(ROOT, "build", "ArunikaVault.json")))["abi"]
    v = w3.eth.contract(address=vault_addr, abi=abi)

    def send(fn):
        tx = fn.build_transaction({"from": owner.address,
                                   "nonce": w3.eth.get_transaction_count(owner.address),
                                   "gasPrice": w3.eth.gas_price})
        tx["gas"] = int(w3.eth.estimate_gas(tx) * 1.2)
        signed = owner.sign_transaction(tx)
        h = w3.eth.send_raw_transaction(signed.raw_transaction)
        r = w3.eth.wait_for_transaction_receipt(h, timeout=180)
        print(f"tx {r.transactionHash.hex()} status {r.status}")
        return r

    if args.action == "pause":
        send(v.functions.pause().transact)
    elif args.action == "unpause":
        send(v.functions.unpause().transact)
    elif args.action == "unfreeze":
        send(v.functions.unfreeze().transact)
    elif args.action == "withdraw":
        send(v.functions.withdraw(int(args.amount * 1e6)).transact)
    elif args.action == "set-agent":
        send(v.functions.setAgent(args.agent).transact)
    elif args.action == "register":
        tp = json.load(open(os.path.join(ROOT, "agent", C.TESTNET_POOL_FILE)))
        base = tp["tokens"][tp["base"]]
        send(v.functions.registerPool(tp["pool"], base, tp["fee"],
             C.TOKENS[tp["base"]]["decimals"], C.TOKENS[tp["quote"]]["decimals"]).transact)
    elif args.action == "amend":
        m = list(v.functions.mandate().call())
        keys = ["maxNotional", "maxDailyLoss", "maxDrawdownBps", "maxStopBps",
                "minRewardRiskBps", "cooldownSeconds", "maxHorizonSeconds",
                "maxSpotDevBps", "exitSlippageBps"]
        for i, k in enumerate(keys):
            flag = k.replace("maxNotional", "max-notional").replace("maxDailyLoss", "max-daily-loss")
            flag = flag.replace("maxDrawdownBps", "max-drawdown-bps").replace("maxStopBps", "max-stop-bps")
            flag = flag.replace("minRewardRiskBps", "min-reward-risk-bps")
            val = getattr(args, flag.replace("-", "_"), None)
            if val is not None:
                m[i] = val
        print("new mandate:", dict(zip(keys, m)))
        send(v.functions.amendMandate(tuple(m)).transact)


if __name__ == "__main__":
    main()
