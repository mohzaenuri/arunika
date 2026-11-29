"""Arunika — robust JSON-RPC client for the public HSK RPCs.

Lessons from research (27 Nov 2026):
- The official RPCs reject Python's default User-Agent with HTTP 403. Send a browser UA.
- Connections drop mid-response (IncompleteRead). Retry with backoff; never let one
  failed read kill the agent loop.
- Keep request rate low (<= ~4 req/s); the VM egress collapses under sustained load.
"""
from __future__ import annotations

import http.client
import json
import time
import urllib.request
import urllib.error

BROWSER_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)


class RpcError(Exception):
    pass


class RpcClient:
    def __init__(self, url: str, timeout: int = 20, max_retries: int = 3):
        self.url = url
        self.timeout = timeout
        self.max_retries = max_retries
        self._id = 0

    def call(self, method: str, params=None):
        """Single JSON-RPC call with retries. Returns the `result` field."""
        body = json.dumps(
            {"jsonrpc": "2.0", "id": self._next_id(), "method": method, "params": params or []}
        ).encode()
        last_err = None
        for attempt in range(self.max_retries):
            try:
                req = urllib.request.Request(
                    self.url,
                    data=body,
                    headers={"Content-Type": "application/json", "User-Agent": BROWSER_UA},
                )
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    payload = json.load(resp)
                if "error" in payload:
                    raise RpcError(f"{method}: {payload['error']}")
                return payload.get("result")
            except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError,
                    ConnectionError, json.JSONDecodeError, http.client.HTTPException) as e:
                last_err = e
                time.sleep(1.5 * (attempt + 1))
        raise RpcError(f"{method} failed after {self.max_retries} tries: {last_err}")

    def eth_call(self, to: str, data: str, block: str = "latest"):
        return self.call("eth_call", [{"to": to, "data": data}, block])

    def chain_id(self) -> int:
        return int(self.call("eth_chainId"), 16)

    def block_number(self) -> int:
        return int(self.call("eth_blockNumber"), 16)

    def gas_price(self) -> int:
        return int(self.call("eth_gasPrice"), 16)

    def get_balance(self, address: str) -> int:
        return int(self.call("eth_getBalance", [address, "latest"]), 16)

    def get_code(self, address: str) -> str:
        return self.call("eth_getCode", [address, "latest"])

    def _next_id(self) -> int:
        self._id += 1
        return self._id
