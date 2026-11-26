import json
import subprocess
import sys

from conftest import DEMO, ROOT


def rpc(messages):
    proc = subprocess.run(
        [sys.executable, "-m", "piitrail", "mcp", "--project", str(DEMO)],
        input="\n".join(json.dumps(m) for m in messages) + "\n",
        capture_output=True, text=True, timeout=120, cwd=ROOT,
    )
    assert proc.returncode == 0, proc.stderr
    return {r["id"]: r for r in map(json.loads, proc.stdout.splitlines())}


def test_mcp_handshake_tools_and_preflight():
    out = rpc([
        {"jsonrpc": "2.0", "id": 1, "method": "initialize",
         "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                    "clientInfo": {"name": "test", "version": "0"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {
            "name": "preflight",
            "arguments": {"sql": "SELECT ticket_id, body FROM mart.ticket_context",
                          "name": "summarize_prompt", "kind": "llm_prompt"}}},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "leaks", "arguments": {}}},
        {"jsonrpc": "2.0", "id": 5, "method": "tools/call",
         "params": {"name": "trace", "arguments": {"target": "exit:ads_audience_sync"}}},
        {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "nope", "arguments": {}}},
        {"jsonrpc": "2.0", "id": 7, "method": "tools/call",
         "params": {"name": "trace", "arguments": {"target": "raw.no.such"}}},
        {"jsonrpc": "2.0", "id": 8, "method": "bogus"},
    ])
    assert out[1]["result"]["serverInfo"]["name"] == "piitrail"
    assert "tools" in out[1]["result"]["capabilities"]
    assert {t["name"] for t in out[2]["result"]["tools"]} == {"preflight", "leaks", "trace"}

    pre = out[3]["result"]
    assert pre["isError"] is False
    assert pre["structuredContent"]["would_leak"] is True
    assert [(a["exit_column"], a["source"]) for a in pre["structuredContent"]["added"]] == \
        [("body", "raw.support_tickets.body")]
    assert json.loads(pre["content"][0]["text"]) == pre["structuredContent"]

    assert len(out[4]["result"]["structuredContent"]["leaks"]) == 4
    ups = out[5]["result"]["structuredContent"]["upstream"]
    assert ups and all(u["masked"] for u in ups)
    assert out[6]["error"]["code"] == -32602
    assert out[7]["result"]["isError"] is True
    assert out[8]["error"]["code"] == -32601
