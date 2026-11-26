"""Table-level SQL lineage helpers.

Reused from ghostlog (github.com/nightmoose/ghostlog, MIT, ghostlog/lineage.py
@ b98ab67, same author). Kept: _name, _target and statement_edges, which PII
Trail uses to order models by their table dependencies. Changed: the target
table is also returned so callers can skip non-DDL statements. See REUSED.md.
"""

from __future__ import annotations

import sqlglot
from sqlglot import exp


def _name(table: exp.Table) -> str:
    parts = [p for p in (table.catalog, table.db, table.name) if p]
    return ".".join(parts).lower()


def _target(stmt: exp.Expression) -> exp.Table | None:
    if isinstance(stmt, (exp.Insert, exp.Create, exp.Merge, exp.Update)):
        node = stmt.this
        if isinstance(node, exp.Schema):
            node = node.this
        if isinstance(node, exp.Table):
            return node
    return None


def statement_edges(stmt: exp.Expression) -> list[tuple[str, str]]:
    """(source_table, target_table) pairs for one parsed statement.

    For a plain SELECT (an exit) the target is the empty string.
    """
    edges: list[tuple[str, str]] = []
    target = _target(stmt)
    tgt = _name(target) if target is not None else ""
    cte_names = {c.alias_or_name.lower() for c in stmt.find_all(exp.CTE)}
    for table in stmt.find_all(exp.Table):
        if table is target:
            continue
        src = _name(table)
        if src and src != tgt and src not in cte_names:
            edge = (src, tgt)
            if edge not in edges:
                edges.append(edge)
    return edges
