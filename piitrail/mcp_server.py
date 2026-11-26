"""A small MCP server (stdio, JSON-RPC 2.0) so coding agents can ask PII Trail first.

Tools:
  preflight  - would adding this SQL (an export/exit or a model) leak PII?
  leaks      - current unmasked PII -> exit paths
  trace      - where a column goes, or what PII feeds an exit

No third-party dependencies: the protocol subset needed for tools is
implemented here (initialize, tools/list, tools/call, ping).
Run: piitrail mcp --project demo/acme
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable

from . import __version__, check, graph

PROTOCOL_VERSION = "2025-06-18"

TOOLS = [
    {
        "name": "preflight",
        "description": (
            "Before adding or changing SQL in this data pipeline, ask whether it would send raw "
            "personal data (emails, names, phones, free text) to an exit such as a CSV export, "
            "reverse-ETL sync, dashboard or LLM prompt. Pass a plain SELECT for a new exit, or a "
            "CREATE TABLE ... AS SELECT for a new model. Returns the leaks it would add, each "
            "with the full path and file:line hops, and how to mask them."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "sql": {"type": "string", "description": "The proposed SQL."},
                "name": {"type": "string",
                         "description": "File name without .sql. Reuse an existing name to test a change to that file."},
                "kind": {"type": "string",
                         "description": "Exit kind for a plain SELECT: csv_export, reverse_etl, dashboard, llm_prompt, ..."},
            },
            "required": ["sql"],
        },
    },
    {
        "name": "leaks",
        "description": "List every current path from a contract-declared PII field to an exit that is never masked.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "trace",
        "description": ("Show where a column's data goes (schema.table.column), or which PII feeds an "
                        "exit (exit:<name>), and where it is masked."),
        "inputSchema": {
            "type": "object",
            "properties": {"target": {"type": "string"}},
            "required": ["target"],
        },
    },
]


class Server:
    def __init__(self, project: str | Path, store: str | Path | None = None):
        self.project = Path(project)
        self.store = Path(store) if store else self.project / "graph"

    # tools -----------------------------------------------------------------
    def tool_preflight(self, args: dict) -> dict:
        return check.preflight(self.project, args["sql"], args.get("name"),
                               args.get("kind") or "unknown")

    def tool_leaks(self, args: dict) -> dict:
        if self.store.exists():
            db = graph.connect(self.store)
            rows = graph.leaks(db)
            db.close()
            return {"leaks": rows}
        return {"leaks": check.analyze(self.project)["leaks"]}

    def tool_trace(self, args: dict) -> dict:
        db = graph.connect(self.store)
        try:
            return graph.trace(db, args["target"])
        finally:
            db.close()

    # protocol --------------------------------------------------------------
    def handle(self, msg: dict) -> dict | None:
        method, mid = msg.get("method"), msg.get("id")
        if mid is None:  # notification
            return None
        try:
            if method == "initialize":
                result: Any = {
                    "protocolVersion": msg.get("params", {}).get("protocolVersion", PROTOCOL_VERSION),
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "piitrail", "version": __version__},
                    "instructions": ("Call preflight before writing SQL that exports, syncs or "
                                     "prompts with customer data."),
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": TOOLS}
            elif method == "tools/call":
                params = msg.get("params") or {}
                fn: Callable | None = getattr(self, f"tool_{params.get('name')}", None)
                if fn is None:
                    return _error(mid, -32602, f"unknown tool {params.get('name')!r}")
                try:
                    out = fn(params.get("arguments") or {})
                    result = {"content": [{"type": "text", "text": json.dumps(out, indent=2)}],
                              "structuredContent": out, "isError": False}
                except Exception as e:  # noqa: BLE001 - tool errors go back to the agent
                    result = {"content": [{"type": "text", "text": f"{type(e).__name__}: {e}"}],
                              "isError": True}
            else:
                return _error(mid, -32601, f"method not found: {method}")
        except Exception as e:  # noqa: BLE001
            return _error(mid, -32603, str(e))
        return {"jsonrpc": "2.0", "id": mid, "result": result}


def _error(mid, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}


def serve(project: str | Path, store: str | Path | None = None,
          stdin=None, stdout=None) -> None:
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    server = Server(project, store)
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            reply = _error(None, -32700, "parse error")
        else:
            reply = server.handle(msg)
        if reply is not None:
            stdout.write(json.dumps(reply) + "\n")
            stdout.flush()
