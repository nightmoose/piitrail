"""Write a self-contained HTML view of the PII graph (no server, no external assets)."""

from __future__ import annotations

import json
from importlib import resources
from pathlib import Path

from . import graph

LAYER_ORDER = {"raw": 0, "stg": 1, "int": 2, "mart": 3}

NODES = """
MATCH (t:Table)-[:HAS_COLUMN]->(c:Column)
RETURN c.fqn AS id, c.table AS table, c.name AS name, c.pii AS pii, c.contract AS contract,
       t.layer AS layer, t.file AS file, t.line AS line
"""
EXITS = "MATCH (x:Exit) RETURN 'exit:' + x.name AS id, x.name AS name, x.kind AS kind, x.file AS file, x.line AS line"
EDGES = """
MATCH (a:Column)-[r:FLOWS_TO]->(b)
RETURN a.fqn AS source, coalesce(b.fqn, 'exit:' + b.name) AS target, r.column AS column,
       r.file AS file, r.line AS line, r.expr AS expr, r.masked AS masked,
       r.function AS function, r.mask_line AS mask_line
"""
PII_PATHS = f"""
MATCH p = (s:Column)-[:FLOWS_TO*1..{graph.MAX_HOPS}]->(x:Exit)
WHERE s.pii IS NOT NULL
RETURN [n IN nodes(p) | coalesce(n.fqn, 'exit:' + n.name)] AS ids,
       [r IN relationships(p) | r.column] AS cols,
       ALL(r IN relationships(p) WHERE r.masked = false) AS leak
"""


def edge_key(source: str, target: str, column: str | None) -> str:
    return f"{source}|{target}|{column or ''}"


def collect(store: str | Path) -> dict:
    """Read the store and classify every node and edge: leak, masked, pii or plain."""
    db = graph.connect(store)
    try:
        nodes = graph.query(db, NODES)
        exits = graph.query(db, EXITS)
        edges = graph.query(db, EDGES)
        paths = graph.query(db, PII_PATHS)
        leaks = graph.leaks(db)
    finally:
        db.close()

    state: dict[str, str] = {}   # edge key -> "leak" | "masked"
    node_state: dict[str, str] = {}
    rank = {"leak": 2, "masked": 1}
    path_list = []
    for p in paths:
        s = "leak" if p["leak"] else "masked"
        keys = [edge_key(a, b, c) for a, b, c in zip(p["ids"], p["ids"][1:], p["cols"])]
        path_list.append({"state": s, "edges": keys, "nodes": p["ids"]})
        for k in keys:
            if rank[s] > rank.get(state.get(k, ""), 0):
                state[k] = s
        for n in p["ids"]:
            if rank[s] > rank.get(node_state.get(n, ""), 0):
                node_state[n] = s

    out_nodes = []
    for n in nodes:
        out_nodes.append({**n, "kind": "column", "rank": LAYER_ORDER.get(n["layer"], 3),
                          "state": node_state.get(n["id"], "plain")})
    for x in exits:
        out_nodes.append({**x, "exit_kind": x["kind"], "kind": "exit", "table": x["id"], "layer": "exit",
                          "rank": max(LAYER_ORDER.values()) + 1,
                          "state": node_state.get(x["id"], "plain")})
    out_edges = []
    for e in edges:
        k = edge_key(e["source"], e["target"], e["column"])
        out_edges.append({**e, "key": k, "state": state.get(k, "plain")})
    out_nodes.sort(key=lambda n: (n["rank"], n["table"], n["id"]))
    out_edges.sort(key=lambda e: e["key"])
    path_list.sort(key=lambda p: (p["state"], p["nodes"]))
    return {
        "nodes": out_nodes, "edges": out_edges, "paths": path_list,
        "leaks": [{"exit": r["exit"], "kind": r["kind"], "column": r["exit_column"],
                   "source": r["source"], "pii": r["pii"]} for r in leaks],
    }


def render(data: dict, title: str = "PII Trail") -> str:
    template = resources.files("piitrail").joinpath("viewer.html").read_text()
    payload = json.dumps(data, sort_keys=True).replace("</", "<\\/")
    return template.replace("__TITLE__", title).replace("__DATA__", payload)


def write_view(store: str | Path, out: str | Path, title: str = "PII Trail") -> Path:
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(collect(store), title))
    return out
