#!/usr/bin/env python3
"""Authenticated, carrier-labelled SOCKS5 probe agent.

Run one instance on each genuinely different carrier network. It only tests
IP:port values explicitly submitted by the central pool; it never scans ports.
"""
from __future__ import annotations
import concurrent.futures
import hmac
import ipaddress
import json
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from pool import test_one

TOKEN = os.environ.get("PROBE_TOKEN", "")
CARRIER = os.environ.get("PROBE_CARRIER", "").strip().lower()
HOST = os.environ.get("PROBE_BIND", "0.0.0.0")
PORT = int(os.environ.get("PROBE_PORT", "8787"))
MAX_ITEMS = 200
ALLOWED = {"telecom", "unicom", "mobile"}

def valid_proxy(value):
    if not isinstance(value, str) or len(value) > 64:
        return False
    m = re.fullmatch(r"([0-9.]+):(\d{1,5})", value)
    if not m:
        return False
    try:
        ipaddress.IPv4Address(m.group(1))
        port = int(m.group(2))
        return 1 <= port <= 65535
    except ValueError:
        return False

class Handler(BaseHTTPRequestHandler):
    server_version = "TGpxProbe/1.0"

    def send_json(self, status, payload):
        raw = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path != "/health":
            return self.send_json(404, {"error": "not found"})
        return self.send_json(200, {"ok": True, "carrier": CARRIER})

    def do_POST(self):
        if self.path != "/probe":
            return self.send_json(404, {"error": "not found"})
        supplied = self.headers.get("Authorization", "")
        expected = "Bearer " + TOKEN
        if not TOKEN or not hmac.compare_digest(supplied, expected):
            return self.send_json(401, {"error": "unauthorized"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 2 or length > 65536:
                return self.send_json(413, {"error": "invalid body size"})
            payload = json.loads(self.rfile.read(length))
            proxies = payload.get("proxies")
            if not isinstance(proxies, list) or len(proxies) > MAX_ITEMS:
                return self.send_json(400, {"error": "proxies must be a list of at most 200 items"})
            proxies = list(dict.fromkeys(x for x in proxies if valid_proxy(x)))
            with concurrent.futures.ThreadPoolExecutor(max_workers=30) as pool:
                results = list(pool.map(test_one, proxies))
            return self.send_json(200, {"carrier": CARRIER, "results": results})
        except Exception:
            return self.send_json(400, {"error": "invalid request"})

    def log_message(self, fmt, *args):
        # Avoid logging authorization headers or request bodies.
        print("[http] " + (fmt % args))

if __name__ == "__main__":
    if not TOKEN or len(TOKEN) < 24:
        raise SystemExit("PROBE_TOKEN must be set and at least 24 characters")
    if CARRIER not in ALLOWED:
        raise SystemExit("PROBE_CARRIER must be telecom, unicom, or mobile")
    print(f"Starting {CARRIER} probe on {HOST}:{PORT}")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
