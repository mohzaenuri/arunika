"""Arunika — one-shot keeper close (30 Nov 2026, perintah user "A").

Menjalankan HANYA keeper (run_keeper) sekali: tutup posisi yang sudah
mencapai target/stop/expiry. TIDAK mengevaluasi sinyal, TIDAK membuka
posisi baru — berbeda dengan main loop penuh (agent.main) yang bisa
membuka posisi baru bila skor lolos.

Jalan:  cd ~/workspace/hsk-arunika && python3 -m agent.close_once \
          >> agent/live-testnet.log 2>&1
"""
from __future__ import annotations

import sys
import time

from agent.main import Agent, load_env
from agent.keeper import run_keeper
from agent.guards import check_close


def main() -> int:
    env = load_env()
    agent = Agent("testnet", env)
    now = int(time.time())
    print(f"{time.strftime('%H:%M:%S')} close_once: RPC chain "
          f"{agent.rpc.chain_id()}, block {agent.rpc.block_number()}", flush=True)
    bal = agent.rpc.get_balance(agent.account.address)
    print(f"{time.strftime('%H:%M:%S')} close_once: agent "
          f"{agent.account.address} HSK {bal / 1e18:.4f}", flush=True)
    positions = agent.vault.open_positions()
    print(f"{time.strftime('%H:%M:%S')} close_once: positionCount "
          f"{agent.vault.position_count()}, open {len(positions)}", flush=True)
    for pos in positions:
        meta = agent.pools.get(pos["pool"])
        print(f"{time.strftime('%H:%M:%S')} close_once: pos #{pos['id']} "
              f"entry ${pos['entryX18'] / 1e18:.2f} "
              f"target ${pos['targetX18'] / 1e18:.2f} "
              f"stop ${pos['stopX18'] / 1e18:.2f} "
              f"expiry {pos['expiry']} (now {now}, "
              f"lewat {now - pos['expiry']} dtk)", flush=True)
        if meta:
            try:
                snap = agent.reader.snapshot(pos["pool"], meta["base"],
                                             meta["quote"])
                print(f"{time.strftime('%H:%M:%S')} close_once: pool spot "
                      f"${snap['spot']:.2f} twap "
                      f"${snap['twap'] if snap['twap'] else None} "
                      f"cardinality {snap['cardinality']}", flush=True)
                reason = check_close(
                    snap.get("twap"), snap.get("spot"),
                    pos["targetX18"] / 1e18, pos["stopX18"] / 1e18,
                    pos["expiry"], now,
                    agent.vault.mandate()["maxSpotDevBps"])
                print(f"{time.strftime('%H:%M:%S')} close_once: "
                      f"check_close -> {reason}", flush=True)
            except Exception as e:
                print(f"{time.strftime('%H:%M:%S')} close_once: snapshot "
                      f"gagal: {e}", flush=True)
    actions = run_keeper(agent.reader, agent.vault, agent.executor,
                         agent.pools, now)
    for a in actions:
        print(f"{time.strftime('%H:%M:%S')} keeper: {a}", flush=True)
    # Verifikasi sesudah close
    after = agent.vault.open_positions()
    nav = agent.vault.nav()
    print(f"{time.strftime('%H:%M:%S')} close_once: sesudah keeper — open "
          f"{len(after)}, NAV ${nav / 1e6:.2f}", flush=True)
    for i in range(agent.vault.position_count()):
        p = agent.vault.position(i)
        print(f"{time.strftime('%H:%M:%S')} close_once: posisi #{i} status "
              f"{p['status_name']}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
