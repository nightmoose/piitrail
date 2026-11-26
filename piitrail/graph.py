"""Write lineage into a Relate store, and answer questions from it with Cypher."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from .lineage import Lineage
from .project import Project

MAX_HOPS = 25


def _relate():
    import relate  # imported lazily so `piitrail --help` works without the native module

    return relate


def connect(store: str | Path, read_only: bool = True):
    store = Path(store)
    if read_only and not store.exists():
        raise FileNotFoundError(f"no Relate store at {store}; run `piitrail build` first")
    return _relate().connect(str(store), read_only=read_only)


def build_store(project: Project, lin: Lineage, store: str | Path) -> dict:
    """Recreate `store` (a Relate directory store) from the project and its lineage.

    The store uses Relate's JSON snapshot codec so the committed graph is
    readable and shows up in a git diff. Nothing time-dependent is written,
    so building twice from the same inputs gives the same graph.
    """
    store = Path(store)
    if store.exists():
        shutil.rmtree(store)
    store.mkdir(parents=True)
    os.environ["RELATE_SNAPSHOT_FORMAT"] = "json"
    db = _relate().connect(str(store))

    contract_cols: dict[str, dict] = {}
    for s in project.sources:
        for f in s.fields:
            contract_cols[f"{s.table}.{f.column}"] = {
                "pii": f.pii, "contract": s.contract_name, "contract_file": s.contract_file,
                "field": f.name, "line": f.line,
            }

    # Tables and columns ---------------------------------------------------------
    tables = []
    for s in project.sources:
        tables.append({"name": s.table, "layer": "raw", "file": s.contract_file, "line": 1,
                       "columns": [f.column for f in s.fields]})
    for m in lin.models:
        if m.kind == "model":
            layer = m.name.split(".")[0] if "." in m.name else "model"
            tables.append({"name": m.name, "layer": layer, "file": m.file, "line": m.line,
                           "columns": [c.lower() for c in m.columns]})
    col_rows = []
    for t in tables:
        for c in t["columns"]:
            fqn = f"{t['name']}.{c}"
            meta = contract_cols.get(fqn, {})
            col_rows.append({"fqn": fqn, "table": t["name"], "name": c,
                             "pii": meta.get("pii"), "contract": meta.get("contract")})
    db.execute(
        "UNWIND $rows AS r CREATE (:Table {name: r.name, layer: r.layer, file: r.file, line: r.line})",
        {"rows": [{k: v for k, v in t.items() if k != "columns"} for t in tables]},
    )
    db.execute(
        "UNWIND $rows AS r MATCH (t:Table {name: r.table}) "
        "CREATE (t)-[:HAS_COLUMN]->(:Column {fqn: r.fqn, table: r.table, name: r.name, "
        "pii: r.pii, contract: r.contract})",
        {"rows": col_rows},
    )

    # Contracts -------------------------------------------------------------------
    db.execute(
        "UNWIND $rows AS r CREATE (:Contract {name: r.name, file: r.file, table: r.table})",
        {"rows": [{"name": s.contract_name, "file": s.contract_file, "table": s.table}
                  for s in project.sources]},
    )
    db.execute(
        "UNWIND $rows AS r MATCH (k:Contract {name: r.contract}), (c:Column {fqn: r.fqn}) "
        "CREATE (k)-[:DECLARES {field: r.field, line: r.line, pii: r.pii}]->(c)",
        {"rows": [{"fqn": fqn, **m} for fqn, m in contract_cols.items()]},
    )

    # Exits -----------------------------------------------------------------------
    exits = [m for m in lin.models if m.kind == "exit"]
    db.execute(
        "UNWIND $rows AS r CREATE (:Exit {name: r.name, kind: r.kind, file: r.file, line: r.line})",
        {"rows": [{"name": m.name, "kind": m.exit_kind, "file": m.file, "line": m.line}
                  for m in exits]},
    )

    # Flows -----------------------------------------------------------------------
    col_edges, exit_edges = [], []
    known = {r["fqn"] for r in col_rows}
    missing = 0
    for m in lin.models:
        for e in m.edges:
            row = {"src": e.src, "dst": e.dst, "column": e.dst_column, "file": e.file,
                   "line": e.line, "expr": e.expr, "masked": e.masked, "method": e.method,
                   "function": e.function, "mask_line": e.mask_line}
            if e.src not in known:
                missing += 1
                continue
            (exit_edges if m.kind == "exit" else col_edges).append(row)
    props = ("{column: r.column, file: r.file, line: r.line, expr: r.expr, masked: r.masked, "
             "method: r.method, function: r.function, mask_line: r.mask_line}")
    db.execute(
        "UNWIND $rows AS r MATCH (a:Column {fqn: r.src}), (b:Column {fqn: r.dst}) "
        f"CREATE (a)-[:FLOWS_TO {props}]->(b)",
        {"rows": col_edges},
    )
    db.execute(
        "UNWIND $rows AS r MATCH (a:Column {fqn: r.src}), (b:Exit {name: r.dst}) "
        f"CREATE (a)-[:FLOWS_TO {props}]->(b)",
        {"rows": exit_edges},
    )

    # Redactions: one node per masking call, attached to the column it produces --
    reds = {}
    for e in lin.edges:
        if e.masked:
            key = (e.dst, e.dst_column, e.function, e.file, e.mask_line)
            reds.setdefault(key, {"dst": e.dst, "column": e.dst_column, "method": e.method,
                                  "function": e.function, "file": e.file, "line": e.mask_line,
                                  "sources": []})["sources"].append(e.src)
    red_rows = list(reds.values())
    db.execute(
        "UNWIND $rows AS r MATCH (c:Column {fqn: r.dst}) "
        "CREATE (:Redaction {method: r.method, function: r.function, file: r.file, line: r.line, "
        "sources: r.sources})-[:APPLIED_AT]->(c)",
        {"rows": [r for r in red_rows if r["dst"] in known]},
    )
    db.execute(
        "UNWIND $rows AS r MATCH (x:Exit {name: r.dst}) "
        "CREATE (:Redaction {method: r.method, function: r.function, file: r.file, line: r.line, "
        "column: r.column, sources: r.sources})-[:APPLIED_AT]->(x)",
        {"rows": [r for r in red_rows if r["dst"] not in known]},
    )

    # Problems the parser hit, so they are visible in the graph too -------------
    if lin.problems:
        db.execute(
            "UNWIND $rows AS r CREATE (:Unparsed {file: r.file, detail: r.detail})",
            {"rows": [{"file": p.file, "detail": p.detail} for p in lin.problems]},
        )
    db.commit()
    db.close()
    return {
        "tables": len(tables), "columns": len(col_rows), "exits": len(exits),
        "flows": len(col_edges) + len(exit_edges), "redactions": len(red_rows),
        "pii_fields": sum(1 for m in contract_cols.values() if m["pii"]),
        "unparsed": len(lin.problems), "dangling_edges": missing,
    }


LEAKS = f"""
MATCH p = (s:Column)-[:FLOWS_TO*1..{MAX_HOPS}]->(x:Exit)
WHERE s.pii IS NOT NULL AND ALL(r IN relationships(p) WHERE r.masked = false)
RETURN s.fqn AS source, s.pii AS pii, s.contract AS contract,
       x.name AS exit, x.kind AS kind, x.file AS exit_file,
       relationships(p)[-1].column AS exit_column,
       [n IN nodes(p)[1..-1] | n.fqn] AS via,
       [r IN relationships(p) | {{file: r.file, line: r.line, expr: r.expr}}] AS hops
"""

MASKED_EXITS = f"""
MATCH p = (s:Column)-[:FLOWS_TO*1..{MAX_HOPS}]->(x:Exit)
WHERE s.pii IS NOT NULL AND ANY(r IN relationships(p) WHERE r.masked = true)
RETURN DISTINCT x.name AS exit, x.kind AS kind, s.fqn AS source,
       relationships(p)[-1].column AS exit_column,
       [r IN relationships(p) WHERE r.masked | r.function + ' at ' + r.file + ':' + toString(r.mask_line)][0] AS masked_by
"""

TRACE_DOWN = f"""
MATCH p = (s:Column {{fqn: $fqn}})-[:FLOWS_TO*1..{MAX_HOPS}]->(t)
RETURN coalesce(t.fqn, t.name) AS target, CASE WHEN t:Exit THEN t.kind ELSE null END AS exit_kind,
       relationships(p)[-1].column AS column, length(p) AS hops,
       ANY(r IN relationships(p) WHERE r.masked = true) AS masked,
       [r IN relationships(p) WHERE r.masked | r.function + ' at ' + r.file + ':' + toString(r.mask_line)][0] AS masked_by,
       relationships(p)[-1].file + ':' + toString(relationships(p)[-1].line) AS at
"""

TRACE_UP_EXIT = f"""
MATCH p = (s:Column)-[:FLOWS_TO*1..{MAX_HOPS}]->(x:Exit {{name: $name}})
WHERE s.pii IS NOT NULL
RETURN s.fqn AS source, s.pii AS pii, relationships(p)[-1].column AS column,
       ANY(r IN relationships(p) WHERE r.masked = true) AS masked,
       [r IN relationships(p) WHERE r.masked | r.function + ' at ' + r.file + ':' + toString(r.mask_line)][0] AS masked_by,
       [n IN nodes(p)[1..-1] | n.fqn] AS via
"""

TRACE_UP_COL = f"""
MATCH p = (s:Column)-[:FLOWS_TO*1..{MAX_HOPS}]->(c:Column {{fqn: $fqn}})
WHERE s.pii IS NOT NULL
RETURN s.fqn AS source, s.pii AS pii, c.name AS column,
       ANY(r IN relationships(p) WHERE r.masked = true) AS masked,
       [r IN relationships(p) WHERE r.masked | r.function + ' at ' + r.file + ':' + toString(r.mask_line)][0] AS masked_by,
       [n IN nodes(p)[1..-1] | n.fqn] AS via
"""


def query(db, cypher: str, params: dict | None = None) -> list[dict]:
    return [dict(r) for r in db.execute(cypher, params or {})]


def leaks(db) -> list[dict]:
    rows = query(db, LEAKS)
    rows.sort(key=lambda r: (r["exit"], r["exit_column"], r["source"], len(r["hops"])))
    return rows


def masked_exits(db) -> list[dict]:
    rows = query(db, MASKED_EXITS)
    rows.sort(key=lambda r: (r["exit"], r["exit_column"], r["source"]))
    return rows


def trace(db, target: str) -> dict:
    """Downstream reach of a column, or the PII feeding an exit or column."""
    if target.startswith("exit:"):
        name = target.split(":", 1)[1]
        if not query(db, "MATCH (x:Exit {name: $n}) RETURN x.name AS n", {"n": name}):
            raise KeyError(f"no exit named {name!r}")
        return {"mode": "exit", "target": name, "upstream": query(db, TRACE_UP_EXIT, {"name": name})}
    found = query(db, "MATCH (c:Column {fqn: $f}) RETURN c.pii AS pii, c.contract AS contract",
                  {"f": target.lower()})
    if not found:
        raise KeyError(f"no column {target!r} (use schema.table.column, or exit:<name>)")
    fqn = target.lower()
    return {
        "mode": "column", "target": fqn, "pii": found[0]["pii"], "contract": found[0]["contract"],
        "downstream": query(db, TRACE_DOWN, {"fqn": fqn}),
        "upstream": query(db, TRACE_UP_COL, {"fqn": fqn}),
    }
