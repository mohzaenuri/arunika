"""Arunika — conversational control: rule-based intent parsing for the chat UI.

Two classes of action:
- AGENT actions (the bot key can do them): tighten stop, retract a position, change
  its own watchlist (stop/resume watching a pool), tighten the mandate (stricter only).
- OWNER actions (need the owner's signature; the vault enforces this): pause/unpause,
  loosen the mandate, withdraw, unfreeze, amend. The chat prepares the exact call and
  marks it pending — the agent NEVER self-loosens.

The chat never invents numbers: every reply quotes the live state file.
"""
from __future__ import annotations

import re


RISK_PRESETS = {
    "low": {"maxNotional": 10_000000, "maxStopBps": 800, "minRewardRiskBps": 200,
            "maxDailyLoss": 5_000000, "label": "low"},
    "medium": {"maxNotional": 20_000000, "maxStopBps": 1200, "minRewardRiskBps": 150,
               "maxDailyLoss": 10_000000, "label": "medium"},
    "high": {"maxNotional": 50_000000, "maxStopBps": 2000, "minRewardRiskBps": 120,
             "maxDailyLoss": 25_000000, "label": "high"},
}


def parse_command(text: str, state: dict) -> dict:
    """Parse one chat message. Returns {reply, action, needs_owner}."""
    t = text.strip().lower()
    positions = state.get("positions", [])
    nav = state.get("nav_usd")
    pnl = state.get("realised_pnl_usd")

    def money(usdv):
        return "n/a" if usdv is None else f"${usdv:,.2f}"

    # ---- status ----
    if re.search(r"\b(pnl|p&l|profit|loss|untung|rugi)\b", t):
        return {"reply": (
            f"Realised P&L so far: {money(pnl)}. NAV: {money(nav)}. "
            f"Open positions: {len(positions)}. "
            f"Daily loss used: {money(state.get('daily_loss_usd'))} of "
            f"{money(state.get('daily_loss_limit_usd'))}. Vault: "
            f"{'PAUSED' if state.get('paused') else 'FROZEN' if state.get('frozen') else 'live'}."
        ), "action": None, "needs_owner": False}

    if re.search(r"\b(position|posisi|watching|watch|pantau)\b", t):
        if not positions:
            return {"reply": "No open positions right now. I'm watching "
                    + ", ".join(state.get("watchlist", [])) + ".", "action": None,
                    "needs_owner": False}
        lines = []
        for p in positions:
            lines.append(
                f"#{p['id']} {p['base']}: entry ${p['entry']:.2f}, target ${p['target']:.2f}, "
                f"stop ${p['stop']:.2f}, notional ${p['notional_usd']:.2f}, "
                f"expires in {p['expires_in']}.")
        return {"reply": "Open positions:\n" + "\n".join(lines), "action": None,
                "needs_owner": False}

    # ---- pause / unpause (owner) ----
    if re.search(r"\bpause\b", t):
        return {"reply": "Pausing is an owner-only action — I can't pause myself. "
                "Prepared: vault.pause(). Sign it with the owner key "
                "(scripts/owner.py --action pause) and I'll stop opening.",
                "action": {"type": "owner_call", "fn": "pause"}, "needs_owner": True}
    if re.search(r"\b(unpause|resume trading|lanjut)\b", t):
        return {"reply": "Unpausing needs the owner key. Prepared: vault.unpause().",
                "action": {"type": "owner_call", "fn": "unpause"}, "needs_owner": True}

    # ---- risk preset ----
    m = re.search(r"risk\s+(low|medium|high)|risiko\s+(rendah|sedang|tinggi)", t)
    if m:
        level = {"rendah": "low", "sedang": "medium", "tinggi": "high"}.get(
            m.group(1) or m.group(2), m.group(1) or m.group(2))
        preset = RISK_PRESETS[level]
        tightening = (preset["maxNotional"] <= state.get("mandate", {}).get("maxNotional", 0)
                      and preset["maxStopBps"] <= state.get("mandate", {}).get("maxStopBps", 0))
        if tightening:
            return {"reply": f"Risk set to {level}: max ${preset['maxNotional']/1e6:.0f} per "
                    f"position, stop max {preset['maxStopBps']/100:.0f}%, daily loss cap "
                    f"${preset['maxDailyLoss']/1e6:.0f}. I'll tighten the mandate now.",
                    "action": {"type": "tighten_mandate", "preset": level},
                    "needs_owner": False}
        return {"reply": f"Risk {level} would LOOSEN the mandate (bigger size / wider stops). "
                "Only the owner can loosen it — prepared the amendment for the owner key.",
                "action": {"type": "owner_call", "fn": "amendMandate", "preset": level},
                "needs_owner": True}

    # ---- position size ----
    m = re.search(r"(?:size|ukuran)[^\d]*\$?(\d+(?:\.\d+)?)", t)
    if m:
        usd = float(m.group(1))
        raw = int(usd * 1e6)
        if raw <= state.get("mandate", {}).get("maxNotional", 0):
            return {"reply": f"Max position size tightened to ${usd:.0f}.",
                    "action": {"type": "tighten_mandate", "maxNotional": raw},
                    "needs_owner": False}
        return {"reply": f"${usd:.0f} per position would loosen the mandate — needs the owner key.",
                "action": {"type": "owner_call", "fn": "amendMandate",
                           "maxNotional": raw}, "needs_owner": True}

    # ---- stop / resume watching a pool (agent-side watchlist) ----
    m = re.search(r"stop (?:trading|watching)\s+(\w+)", t)
    if m:
        asset = m.group(1).upper()
        return {"reply": f"OK — I'll stop opening on {asset}. Open positions on {asset} "
                "are untouched (close them or let the vault settle them).",
                "action": {"type": "watchlist_remove", "asset": asset}, "needs_owner": False}
    m = re.search(r"(?:resume|watch)\s+(\w+)", t)
    if m and "watch" in t:
        asset = m.group(1).upper()
        return {"reply": f"Watching {asset} again.",
                "action": {"type": "watchlist_add", "asset": asset}, "needs_owner": False}

    # ---- close a position (agent retracts; counts as a loss at TWAP) ----
    m = re.search(r"close (?:position )?#?(\d+)", t)
    if m:
        pid = int(m.group(1))
        return {"reply": f"Closing position #{pid} now (retract — it counts as a realised "
                "loss at the TWAP, so the record stays honest).",
                "action": {"type": "retract", "id": pid}, "needs_owner": False}

    # ---- journal / why ----
    if re.search(r"\b(why|kenapa|alasan|journal|log)\b", t):
        entries = state.get("journal", [])[-5:]
        if not entries:
            return {"reply": "No decisions logged yet this run.", "action": None,
                    "needs_owner": False}
        return {"reply": "Recent decisions:\n" + "\n".join(
            f"- {e}" for e in entries), "action": None, "needs_owner": False}

    return {"reply": ("I can: show positions / P&L, pause (owner), set risk low/medium/high, "
                      "set size $X, stop/resume watching a pool, close position #N, "
                      "or show the journal. What would you like?"),
            "action": None, "needs_owner": False}
