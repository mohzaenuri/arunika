"""Arunika — UI server (stdlib http.server only).

Serves ui/ static files plus:
  GET  /api/state  -> the agent's state.json (positions, P&L, journal, mandate)
  POST /api/chat   -> {"text": "..."} -> parsed reply; agent actions are queued to
                     agent/chat_inbox.json for main.py; owner actions stay pending.
"""
from __future__ import annotations

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .chat import parse_command
from .config import UI_HOST, UI_PORT, STATE_FILE

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
UI_DIR = os.path.join(ROOT, "ui")


def load_state() -> dict:
    path = os.path.join(HERE, STATE_FILE)
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    return {"status": "agent not running yet", "positions": [], "journal": []}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # keep stdout clean
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/api/state":
            return self._json(load_state())
        path = self.path.lstrip("/") or "index.html"
        fpath = os.path.join(UI_DIR, path)
        if not os.path.isfile(fpath):
            fpath = os.path.join(UI_DIR, "index.html")
        ctype = "text/html"
        if fpath.endswith(".js"):
            ctype = "application/javascript"
        elif fpath.endswith(".css"):
            ctype = "text/css"
        with open(fpath, "rb") as f:
            body = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path != "/api/chat":
            return self._json({"error": "not found"}, 404)
        length = int(self.headers.get("Content-Length", 0))
        payload = json.loads(self.rfile.read(length) or b"{}")
        text = payload.get("text", "")
        state = load_state()
        result = parse_command(text, state)
        # Queue agent-side actions for main.py; owner actions stay visible as pending.
        if result.get("action") and not result.get("needs_owner"):
            inbox = os.path.join(HERE, "chat_inbox.json")
            queue = []
            if os.path.exists(inbox):
                with open(inbox) as f:
                    queue = json.load(f)
            queue.append({"text": text, "action": result["action"]})
            with open(inbox, "w") as f:
                json.dump(queue, f)
        return self._json(result)


def serve():
    print(f"Arunika UI: http://{UI_HOST}:{UI_PORT}")
    ThreadingHTTPServer((UI_HOST, UI_PORT), Handler).serve_forever()


if __name__ == "__main__":
    serve()
