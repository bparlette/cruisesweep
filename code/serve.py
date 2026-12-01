#!/usr/bin/env python3
"""
Tiny local server for the cruise tracker dashboard.
Serves dashboard.html and persists 👍/👎 votes and 📌 watches into cruises.db
so sweeps honor them (dismissed deals stay dismissed; watched deals alert).

Run:  python3 ~/workspace/cruise-tracker/scripts/serve.py [port]   (default 8931)
Open: http://localhost:8931/
If the page is opened as a file instead, votes fall back to localStorage and the
page's "Export votes" button produces data/votes_export.json, which the next
sweep imports automatically.
"""
import datetime as dt
import json
import os
import sqlite3
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE = os.path.expanduser("~/workspace/cruise-tracker")
DB = os.path.join(BASE, "data", "cruises.db")
DASH = os.path.join(BASE, "dashboard.html")

def db():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    return conn

class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path in ("/", "/dashboard.html", "/index.html"):
            try:
                data = open(DASH, "rb").read()
            except FileNotFoundError:
                return self._json({"error": "dashboard not built yet"}, 404)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        elif self.path == "/api/state":
            conn = db()
            votes = {r["deal_key"]: r["vote"] for r in conn.execute("SELECT * FROM votes")}
            watches = {r["deal_key"]: r["ts"] for r in conn.execute("SELECT * FROM watches")}
            conn.close()
            self._json({"votes": votes, "watches": watches})
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
            payload = json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            return self._json({"error": "bad json"}, 400)
        key = payload.get("deal_key")
        if not key:
            return self._json({"error": "deal_key required"}, 400)
        conn = db()
        now = dt.datetime.now().isoformat(timespec="seconds")
        if self.path == "/api/vote":
            v = payload.get("vote")
            if v in ("up", "down"):
                conn.execute("INSERT OR REPLACE INTO votes VALUES (?,?,?)", (key, v, now))
            else:
                conn.execute("DELETE FROM votes WHERE deal_key=?", (key,))
        elif self.path == "/api/watch":
            if payload.get("watch"):
                base = None
                row = conn.execute(
                    "SELECT total2 FROM observations WHERE deal_key=? ORDER BY sweep_id DESC LIMIT 1",
                    (key,)).fetchone()
                if row:
                    base = row["total2"]
                conn.execute("INSERT OR REPLACE INTO watches VALUES (?,?,?)", (key, now, base))
            else:
                conn.execute("DELETE FROM watches WHERE deal_key=?", (key,))
        else:
            conn.close()
            return self._json({"error": "not found"}, 404)
        conn.commit()
        conn.close()
        self._json({"ok": True})

if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8931
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
