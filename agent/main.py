"""Arunika — agent main loop.

Every STRATEGY.loop_seconds:
  1. read vault state (mandate / NAV / daily loss / paused / frozen / open positions)
  2. per watched pool: snapshot (spot + 5-min TWAP + liquidity), CEX fair value, score
  3. open when score >= min AND every deterministic guard passes (the vault re-checks)
  4. keeper: settle due positions (target / stop / expiry)
  5. trailing: tighten stops as positions gain (DESK ladder, adapted)
  6. chat inbox: execute queued agent-side commands
  7. write state.json for the UI

Run:  python3 -m agent.main --network testnet
UI:   http://127.0.0.1:8787 (served in-process)
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from agent import config as C
from agent.rpc import RpcClient, RpcError
from agent.prices import PoolReader, fair_value
from agent.signals import TwapHistory, score_pool, suggest_levels, suggest_confidence
from agent.guards import check_open
from agent.vault import Vault
from agent.executor import Executor
from agent.keeper import run_keeper
from agent.chat import RISK_PRESETS


def load_env():
    env = {}
    path = os.path.join(HERE, ".env")
    if os.path.exists(path):
        for line in open(path):
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    return env


def load_testnet_pool():
    path = os.path.join(HERE, C.TESTNET_POOL_FILE)
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    return None


class Agent:
    def __init__(self, network: str, env: dict):
        self.network = network
        self.env = env
        net = C.NETWORKS[network]
        self.rpc = RpcClient(net["rpc"])
        self.pools = {}       # pool address -> {"base":, "quote":, "fee":}
        self.watchlist = []   # asset symbols watched
        token_addresses = None
        if network == "mainnet":
            for asset, meta in C.POOLS_MAINNET.items():
                self.pools[meta["pool"]] = {"base": asset, "quote": meta["quote"],
                                           "fee": meta["fee"]}
                self.watchlist.append(asset)
        else:
            tp = load_testnet_pool()
            if tp:
                self.pools[tp["pool"]] = {"base": tp["base"], "quote": tp["quote"],
                                          "fee": tp["fee"]}
                self.watchlist.append(tp["base"])
                token_addresses = tp.get("tokens")
        self.reader = PoolReader(self.rpc, token_addresses)
        self.histories = {p: TwapHistory() for p in self.pools}
        self.journal: list[str] = []
        self.initial_nav_usd = None
        self.vault = None
        self.executor = None
        self._setup_web3()

    def _setup_web3(self):
        from web3 import Web3
        from eth_account import Account
        net = C.NETWORKS[self.network]
        # The public HSK RPC rejects default Python user-agents (HTTP 403) —
        # send a browser UA on every request. NOTE (29 Nov 2026): web3.py
        # REPLACES its default headers when custom headers are given, so
        # Content-Type: application/json must be set explicitly too — without
        # it the RPC answers HTTP 415.
        self.w3 = Web3(Web3.HTTPProvider(
            net["rpc"],
            request_kwargs={"headers": {"Content-Type": "application/json",
                "User-Agent":
                "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"}}))
        key = self.env.get("AGENT_PRIVATE_KEY", "")
        if not key:
            raise SystemExit("AGENT_PRIVATE_KEY missing in agent/.env (testnet key only)")
        self.account = Account.from_key(key)
        vault_addr = self.env.get("VAULT_ADDRESS", "")
        if not vault_addr:
            raise SystemExit("VAULT_ADDRESS missing in agent/.env — run scripts/deploy.py first")
        self.vault = Vault(self.w3, vault_addr)
        self.executor = Executor(self.vault, self.account)

    # ---------------------------------------------------------------- helpers
    def log(self, msg: str):
        line = f"{time.strftime('%H:%M:%S')} {msg}"
        print(line, flush=True)
        self.journal.append(line)
        self.journal = self.journal[-50:]

    def activity_proxy(self, pool: str, now: float) -> int:
        """Swaps/hour proxy: TWAP moves in the last hour (no log scan — the public
        RPC is flaky on big ranges). Labelled as a proxy in the journal."""
        h = self.histories[pool].series
        moves = 0
        prev = None
        for t, v in h:
            if t < now - 3600:
                continue
            if prev is not None and abs(v - prev) / prev > 0.0001:
                moves += 1
            prev = v
        return moves

    def day_range_bps(self, pool: str, now: float):
        h = [v for t, v in self.histories[pool].series if t >= now - 86400]
        if len(h) < 2:
            return None
        return (max(h) - min(h)) / min(h) * 10000

    # ---------------------------------------------------------------- cycle
    def cycle(self):
        now = int(time.time())
        try:
            mandate = self.vault.mandate()
            nav_raw = self.vault.nav()
            daily_loss = self.vault.daily_loss()
            paused = self.vault.paused()
            frozen = self.vault.frozen()
        except Exception as e:
            self.log(f"vault read failed: {e}")
            return
        nav_usd = nav_raw / 1e6
        if self.initial_nav_usd is None:
            self.initial_nav_usd = nav_usd

        open_positions = self.vault.open_positions()
        open_by_pool = {p["pool"]: p for p in open_positions}

        # ---- trailing stops (DESK ladder, adapted) ----
        for pos in open_positions:
            meta = self.pools.get(pos["pool"])
            if not meta:
                continue
            try:
                snap = self.reader.snapshot(pos["pool"], meta["base"], meta["quote"])
            except RpcError:
                continue
            entry = pos["entryX18"] / 1e18
            twap = snap.get("twap") or 0
            if twap <= 0:
                continue
            stop = pos["stopX18"] / 1e18
            new_stop = None
            if twap >= entry * 1.20 and stop < entry * 1.10:
                new_stop = entry * 1.10  # lock half the gain
            elif twap >= entry * 1.10 and stop < entry:
                new_stop = entry  # breakeven
            if new_stop:
                try:
                    self.executor.tighten_stop(pos["id"], new_stop)
                    self.log(f"trailing: tightened stop #{pos['id']} to ${new_stop:.2f}")
                except Exception as e:
                    self.log(f"trailing #{pos['id']} failed: {e}")

        # ---- scoring + opens ----
        scores = {}
        if not paused and not frozen and len(open_positions) < C.STRATEGY["max_open_positions"]:
            for pool, meta in self.pools.items():
                if meta["base"] not in self.watchlist:
                    continue
                if pool in open_by_pool:
                    continue
                try:
                    snap = self.reader.snapshot(pool, meta["base"], meta["quote"])
                except RpcError as e:
                    self.log(f"{meta['base']}: pool read failed: {e}")
                    continue
                if snap.get("twap"):
                    self.histories[pool].add(now, snap["twap"])
                pair = C.STRATEGY["cex"]["gateio_pairs"].get(meta["base"])
                cgid = C.STRATEGY["cex"]["coingecko_ids"].get(meta["base"])
                fair, src = fair_value(meta["base"], pair, cgid) if pair else (None, None)
                res = score_pool(snap, fair, self.histories[pool],
                                 self.activity_proxy(pool, now),
                                 self.day_range_bps(pool, now), now,
                                 C.STRATEGY["weights"])
                scores[pool] = {**res, "fair": fair, "fair_src": src,
                                "spot": snap.get("spot"), "twap": snap.get("twap")}
                if res["score"] < C.STRATEGY["min_score"]:
                    if res.get("reason"):
                        self.log(f"{meta['base']}: pass ({res['reason']})")
                    continue
                entry = snap["twap"]
                # Target a 1.70:1 reward/risk, not the mandate minimum 1.50:1:
                # the vault re-checks the ratio against the TWAP it reads at
                # execution time, and a TWAP that drifted up since this
                # snapshot shrinks reward / grows risk. At exactly 1.50 the
                # on-chain check reverts ("reward/risk") — the same float
                # boundary trap as the 27 Nov replay. +20 bps of margin.
                target, stop = suggest_levels(entry, res["score"],
                                              self.day_range_bps(pool, now),
                                              mandate["maxStopBps"],
                                              mandate["minRewardRiskBps"] + 20)
                conf = suggest_confidence(res["score"])
                amount_in = mandate["maxNotional"]
                ok, reasons = check_open(
                    mandate=mandate, pool_allowed=True,
                    cardinality=snap["cardinality"], twap=entry, spot=snap["spot"],
                    target=target, stop=stop, expiry=now + 12 * 3600, now=now,
                    confidence_bps=conf, amount_in=amount_in,
                    last_open_at=self.vault.last_open_at(),
                    daily_loss=daily_loss, open_on_pool=False,
                    pool_fee=meta["fee"])
                if not ok:
                    self.log(f"{meta['base']}: score {res['score']} but guard refused: "
                             + "; ".join(reasons))
                    continue
                try:
                    receipt = self.executor.open_long(
                        pool, target, stop, now + 12 * 3600, conf, amount_in,
                        snap["spot"], C.TOKENS[meta["base"]]["decimals"],
                        C.TOKENS[meta["quote"]]["decimals"])
                    self.log(f"OPENED {meta['base']} ${amount_in/1e6:.0f} "
                             f"entry ${entry:.2f} target ${target:.2f} stop ${stop:.2f} "
                             f"score {res['score']} tx {receipt.transactionHash.hex()[:18]}...")
                except Exception as e:
                    self.log(f"{meta['base']}: open failed: {e}")
        elif paused or frozen:
            self.log(f"holding: vault {'paused' if paused else 'frozen'}")

        # ---- keeper ----
        for a in run_keeper(self.reader, self.vault, self.executor, self.pools, now):
            self.log(f"keeper: {a}")

        # ---- chat inbox ----
        self._process_inbox()

        # ---- state for the UI ----
        self._write_state(mandate, nav_usd, daily_loss, paused, frozen,
                          open_positions, scores, now)

    def _process_inbox(self):
        path = os.path.join(HERE, "chat_inbox.json")
        if not os.path.exists(path):
            return
        with open(path) as f:
            queue = json.load(f)
        remaining = []
        for item in queue:
            action = item["action"]
            try:
                if action["type"] == "retract":
                    self.executor.retract(action["id"])
                    self.log(f"chat: retracted position #{action['id']}")
                elif action["type"] == "tighten_mandate":
                    m = self.vault.mandate()
                    if "preset" in action:
                        p = RISK_PRESETS[action["preset"]]
                        m.update({k: p[k] for k in
                                  ("maxNotional", "maxStopBps", "minRewardRiskBps",
                                   "maxDailyLoss") if k in p})
                    else:
                        m.update({k: v for k, v in action.items()
                                  if k in m and k != "type"})
                    # agent-side tighten only: build the tx via the vault contract
                    fn = self.vault.contract.functions.tightenMandate(tuple(m[k] for k in [
                        "maxNotional", "maxDailyLoss", "maxDrawdownBps", "maxStopBps",
                        "minRewardRiskBps", "cooldownSeconds", "maxHorizonSeconds",
                        "maxSpotDevBps", "exitSlippageBps"]))
                    self.vault._send(self.account, fn)
                    self.log(f"chat: mandate tightened ({action})")
                elif action["type"] == "watchlist_remove":
                    if action["asset"] in self.watchlist:
                        self.watchlist.remove(action["asset"])
                    self.log(f"chat: stopped watching {action['asset']}")
                elif action["type"] == "watchlist_add":
                    if action["asset"] not in self.watchlist:
                        self.watchlist.append(action["asset"])
                    self.log(f"chat: watching {action['asset']} again")
                else:
                    remaining.append(item)
            except Exception as e:
                self.log(f"chat action failed {action}: {e}")
                remaining.append(item)
        with open(path, "w") as f:
            json.dump(remaining, f)

    def _write_state(self, mandate, nav_usd, daily_loss, paused, frozen,
                     open_positions, scores, now):
        unrealised = 0.0
        pos_list = []
        for p in open_positions:
            meta = self.pools.get(p["pool"], {})
            entry = p["entryX18"] / 1e18
            mark = entry
            try:
                snap = self.reader.snapshot(p["pool"], meta["base"], meta["quote"])
                if snap.get("twap"):
                    mark = snap["twap"]
            except RpcError:
                pass
            notional_usd = p["notional"] / 1e6
            base_human = p["baseAmount"] / (10 ** C.TOKENS[meta["base"]]["decimals"])
            unrealised += base_human * mark - notional_usd
            pos_list.append({
                "id": p["id"], "base": meta.get("base", "?"),
                "pool": p["pool"], "entry": entry,
                "target": p["targetX18"] / 1e18, "stop": p["stopX18"] / 1e18,
                "notional_usd": round(notional_usd, 2),
                "mark": round(mark, 4),
                "unrealised_usd": round(base_human * mark - notional_usd, 2),
                "confidence": p["confidenceBps"] / 100,
                "expires_in": max(0, p["expiry"] - now) // 60,
            })
        realised = None
        if self.initial_nav_usd is not None:
            # NAV change minus the open positions' unrealised part = realised.
            realised = nav_usd - self.initial_nav_usd - unrealised
        state = {
            "network": self.network,
            "vault": self.vault.address,
            "agent": self.account.address,
            "updated_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)),
            "nav_usd": round(nav_usd, 2),
            "realised_pnl_usd": None if realised is None else round(realised, 2),
            "daily_loss_usd": daily_loss / 1e6,
            "daily_loss_limit_usd": mandate["maxDailyLoss"] / 1e6,
            "paused": paused, "frozen": frozen,
            "mandate": {k: v for k, v in mandate.items()},
            "watchlist": list(self.watchlist),
            "positions": pos_list,
            "scores": scores,
            "journal": self.journal[-20:],
        }
        with open(os.path.join(HERE, C.STATE_FILE), "w") as f:
            json.dump(state, f, indent=2)

    def run(self):
        self.log(f"Arunika agent starting on {self.network} "
                 f"(vault {self.vault.address}, agent {self.account.address})")
        try:
            chain = self.rpc.chain_id()
            self.log(f"RPC chain id: {chain} (expect {C.NETWORKS[self.network]['chain_id']})")
        except RpcError as e:
            self.log(f"RPC check failed: {e}")
        while True:
            try:
                self.cycle()
            except Exception as e:
                self.log(f"cycle error: {e}")
            time.sleep(C.STRATEGY["loop_seconds"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--network", default="testnet", choices=["mainnet", "testnet"])
    args = ap.parse_args()
    env = load_env()
    agent = Agent(args.network, env)
    # UI in-process so one command starts everything.
    from agent.server import serve
    threading.Thread(target=serve, daemon=True).start()
    agent.run()


if __name__ == "__main__":
    main()
