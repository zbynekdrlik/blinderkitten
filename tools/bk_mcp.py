#!/usr/bin/env python3
"""Client for BlinderKitten's MCP server (bk-patch 0003, Preferences > MCP).

Runs ON songs-snv (the server listens on loopback only). Standard library only.

    python bk_mcp.py tools                      list tool names
    python bk_mcp.py call <tool> '<json args>'  call one tool, print its JSON result
    python bk_mcp.py call <tool> @args.json     arguments from a file

The bearer comes from %APPDATA%\\BlinderKitten\\MCP\\claude.token (BK writes it the first
time MCP is enabled), or from --token-file. Exit 1 on any transport or tool error.
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.request

PROTOCOL = "2025-11-25"


def default_token_file():
    return os.path.join(os.environ.get("APPDATA", ""), "BlinderKitten", "MCP", "claude.token")


class McpError(Exception):
    status = None  # of a refused HTTP request; 404 = BK does not know this session (any more)


class Client:
    def __init__(self, token, port=42002, host="127.0.0.1", timeout=30):
        self.url = f"http://{host}:{port}/mcp"
        self.token = token
        self.timeout = timeout
        self.session = None
        self.next_id = 1

    def _post(self, message):
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "Authorization": "Bearer " + self.token,
        }
        if self.session:
            headers["Mcp-Session-Id"] = self.session
            headers["MCP-Protocol-Version"] = PROTOCOL
        req = urllib.request.Request(self.url, json.dumps(message).encode(), headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                session = r.headers.get("Mcp-Session-Id")
                body = r.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            error = McpError(f"HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:500]}")
            error.status = e.code
            raise error from e
        if session:
            self.session = session
        return json.loads(body) if body.strip() else None

    def request(self, method, params=None):
        msg = {"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params or {}}
        self.next_id += 1
        reply = self._post(msg)
        if reply is None:
            raise McpError(f"{method}: empty reply")
        if "error" in reply:
            raise McpError(f"{method}: {reply['error'].get('message')} {reply['error'].get('data', '')}")
        return reply["result"]

    def connect(self):
        self.request("initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
                                    "clientInfo": {"name": "bk_mcp", "version": "1"}})
        if not self.session:
            raise McpError("initialize: no Mcp-Session-Id in the reply")
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return self

    def tools(self):
        names, cursor = [], None
        while True:
            res = self.request("tools/list", {"cursor": cursor} if cursor else {})
            names += [t["name"] for t in res["tools"]]
            cursor = res.get("nextCursor")
            if not cursor:
                return names

    def call(self, name, arguments):
        res = self.request("tools/call", {"name": name, "arguments": arguments})
        if res.get("isError"):
            raise McpError(f"{name}: " + " ".join(c.get("text", "") for c in res.get("content", [])))
        return res.get("structuredContent")


def parse_args_value(text):
    if text.startswith("@"):
        with open(text[1:], encoding="utf-8") as f:
            return json.load(f)
    return json.loads(text) if text else {}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=42002)
    ap.add_argument("--token-file", default=None)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("tools")
    c = sub.add_parser("call")
    c.add_argument("tool")
    c.add_argument("arguments", nargs="?", default="")
    a = ap.parse_args(argv)
    token_file = a.token_file or default_token_file()
    try:
        with open(token_file, encoding="utf-8") as f:
            token = f.read().strip()
    except OSError as e:
        print(f"bk_mcp: cannot read token {token_file}: {e}", file=sys.stderr)
        return 1
    try:
        cl = Client(token, a.port).connect()
        if a.cmd == "tools":
            print("\n".join(cl.tools()))
        else:
            print(json.dumps(cl.call(a.tool, parse_args_value(a.arguments)), indent=1, ensure_ascii=False))
    except (McpError, OSError, ValueError) as e:
        print(f"bk_mcp: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
