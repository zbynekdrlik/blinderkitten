"""bk_mcp.py against a stand-in for BK's MCP server (an external HTTP service), with the
same request rules as OrganicUI's McpCore.cpp: Accept, Bearer, session id, protocol header."""
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bk_mcp

TOKEN = "test-bearer-for-the-stand-in-server"
SESSION = "sess-1"


class Handler(BaseHTTPRequestHandler):
    log: list = []  # noqa: RUF012

    def log_message(self, *a):
        pass

    def reply(self, status, body=None, session=None):
        data = json.dumps(body).encode() if body is not None else b""
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        if session:
            self.send_header("Mcp-Session-Id", session)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        msg = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Handler.log.append((msg.get("method"), dict(self.headers)))
        accept = self.headers.get("Accept", "")
        if "application/json" not in accept or "text/event-stream" not in accept:
            return self.reply(406)
        if self.headers.get("Authorization") != "Bearer " + TOKEN:
            return self.reply(401, {"jsonrpc": "2.0", "id": msg.get("id"), "error": {"code": -32001, "message": "Authentication required"}})
        m = msg["method"]
        if m == "initialize":
            return self.reply(200, {"jsonrpc": "2.0", "id": msg["id"], "result": {"protocolVersion": "2025-11-25"}}, SESSION)
        if self.headers.get("Mcp-Session-Id") != SESSION or self.headers.get("MCP-Protocol-Version") != "2025-11-25":
            return self.reply(404)
        if m == "notifications/initialized":
            return self.reply(202)
        if m == "tools/list":
            if msg["params"].get("cursor") == "p2":
                return self.reply(200, {"jsonrpc": "2.0", "id": msg["id"], "result": {"tools": [{"name": "bk_save"}]}})
            return self.reply(200, {"jsonrpc": "2.0", "id": msg["id"], "result": {"tools": [{"name": "organic_browse"}], "nextCursor": "p2"}})
        if m == "tools/call":
            name = msg["params"]["name"]
            if name == "organic_remove":
                return self.reply(200, {"jsonrpc": "2.0", "id": msg["id"], "result": {"isError": True, "content": [{"type": "text", "text": "Object changed since inspection"}]}})
            return self.reply(200, {"jsonrpc": "2.0", "id": msg["id"], "result": {"isError": False, "structuredContent": {"echo": msg["params"]["arguments"]}}})
        return self.reply(200, {"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32601, "message": "Method not found"}})


@pytest.fixture
def server():
    Handler.log = []
    srv = HTTPServer(("127.0.0.1", 0), Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield srv.server_address[1]
    srv.shutdown()


def test_session_flow_and_tools_paging(server):
    cl = bk_mcp.Client(TOKEN, server).connect()
    assert cl.tools() == ["organic_browse", "bk_save"]
    methods = [m for m, _ in Handler.log]
    assert methods[:2] == ["initialize", "notifications/initialized"]


def test_call_returns_structured_content(server):
    cl = bk_mcp.Client(TOKEN, server).connect()
    assert cl.call("organic_set_value", {"handle": "h1", "value": 0.5}) == {"echo": {"handle": "h1", "value": 0.5}}


def test_tool_error_raises(server):
    cl = bk_mcp.Client(TOKEN, server).connect()
    with pytest.raises(bk_mcp.McpError, match="Object changed since inspection"):
        cl.call("organic_remove", {"handle": "h1"})


def test_wrong_token_raises(server):
    with pytest.raises(bk_mcp.McpError, match="HTTP 401"):
        bk_mcp.Client("wrong", server).connect()


def test_cli_exit_codes(server, tmp_path, capsys):
    tok = tmp_path / "claude.token"
    tok.write_text(TOKEN + "\n")
    args = tmp_path / "a.json"
    args.write_text('{"path": "C:/x.olga"}')
    assert bk_mcp.main(["--port", str(server), "--token-file", str(tok), "call", "bk_save", "@" + str(args)]) == 0
    assert json.loads(capsys.readouterr().out) == {"echo": {"path": "C:/x.olga"}}
    assert bk_mcp.main(["--port", str(server), "--token-file", str(tok), "call", "organic_remove", "{}"]) == 1
    assert bk_mcp.main(["--port", str(server), "--token-file", str(tmp_path / "missing"), "tools"]) == 1
