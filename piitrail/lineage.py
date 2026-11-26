"""Column-level lineage with masking detection, from SQL files.

Every output column of every model (CREATE TABLE ... AS SELECT) and exit
(a SELECT file with a "-- exit: kind=..." header) is traced back to the
source columns it is computed from. Each source -> output edge records the
file and line of the projection and whether a masking function (hash,
redaction, truncation, counting) sits between the source and the output.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import sqlglot
from sqlglot import exp
from sqlglot.lineage import Node, lineage
from sqlglot.optimizer.qualify import qualify

from ._ghostlog import _name, _target, statement_edges
from .project import Project

EXIT_HEADER = re.compile(r"^\s*--\s*exit:\s*(.*)$", re.MULTILINE)


@dataclass
class Edge:
    src: str                  # "schema.table.column"
    dst: str                  # "schema.table.column", or the exit name for exits
    dst_column: str
    file: str
    line: int
    expr: str                 # the projection, as SQL
    masked: bool = False
    method: str | None = None     # e.g. "hash"
    function: str | None = None   # e.g. "sha2"
    mask_line: int | None = None


@dataclass
class Model:
    name: str                 # table name, or exit name
    kind: str                 # "model" or "exit"
    file: str
    line: int
    exit_kind: str | None = None
    columns: list[str] = field(default_factory=list)
    reads: list[str] = field(default_factory=list)
    edges: list[Edge] = field(default_factory=list)


@dataclass
class Problem:
    file: str
    detail: str


@dataclass
class Lineage:
    models: list[Model] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)

    @property
    def edges(self) -> list[Edge]:
        return [e for m in self.models for e in m.edges]


def _min_line(node: exp.Expression) -> int | None:
    lines = [i.meta.get("line") for i in node.find_all(exp.Identifier) if i.meta.get("line")]
    return min(lines) if lines else None


def _func_name(f: exp.Func) -> str:
    if isinstance(f, exp.Anonymous):
        return str(f.name).lower()
    return f.sql_name().lower()


def _nested(schema: dict[str, dict[str, str]]) -> dict:
    out: dict = {}
    for table, cols in schema.items():
        parts = table.split(".")
        d = out
        for p in parts[:-1]:
            d = d.setdefault(p, {})
        d[parts[-1]] = dict(cols)
    return out


def _masker_between(parent: Node, child: Node, maskers: dict[str, str]):
    """If `child`'s column is wrapped by a masking function inside `parent`'s
    expression, return (method, function, line)."""
    tbl, _, col = child.name.rpartition(".")
    for c in parent.expression.find_all(exp.Column):
        if c.name.lower() != col.lower():
            continue
        if tbl and c.table and c.table.lower() != tbl.lower():
            continue
        node = c.parent
        while node is not None and node is not parent.expression.parent:
            if isinstance(node, exp.Func):
                fname = _func_name(node)
                if fname in maskers:
                    return maskers[fname], fname, _min_line(node)
            node = node.parent
    return None


def _paths(node: Node, path: list[Node] | None = None):
    path = (path or []) + [node]
    if not node.downstream:
        yield path
        return
    for child in node.downstream:
        yield from _paths(child, path)


def _parse_file(path: Path, project: Project, is_exit: bool, problems: list[Problem]):
    text = path.read_text()
    rel = project.rel(path)
    try:
        stmts = [s for s in sqlglot.parse(text, read=project.dialect) if s is not None]
    except sqlglot.errors.ParseError as e:
        problems.append(Problem(rel, f"parse error: {str(e).splitlines()[0]}"))
        return None
    for stmt in stmts:
        if is_exit and isinstance(stmt, exp.Query):
            m = EXIT_HEADER.search(text)
            attrs = dict(kv.split("=", 1) for kv in (m.group(1).split() if m else []) if "=" in kv)
            model = Model(name=attrs.get("name", path.stem), kind="exit", file=rel,
                          line=_min_line(stmt) or 1, exit_kind=attrs.get("kind", "unknown"))
            return model, stmt, stmt
        target = _target(stmt)
        if not is_exit and isinstance(stmt, exp.Create) and target is not None \
                and isinstance(stmt.expression, exp.Query):
            model = Model(name=_name(target), kind="model", file=rel, line=_min_line(stmt) or 1)
            return model, stmt, stmt.expression
    problems.append(Problem(rel, "no CREATE TABLE ... AS SELECT" if not is_exit else "no SELECT"))
    return None


def _order(items):
    """Topologically order (model, stmt, query) so upstream models come first."""
    by_name = {m.name: (m, s, q) for m, s, q in items if m.kind == "model"}
    deps = {m.name: [src for src, _ in statement_edges(s)] for m, s, _ in items}
    done: list = []
    seen: set[str] = set()

    def visit(key: str, stack: tuple = ()):
        if key in seen or key in stack:
            return
        for d in deps.get(key, []):
            if d in by_name:
                visit(d, stack + (key,))
        seen.add(key)
        done.append(key)

    for m, _, _ in sorted(items, key=lambda t: (t[0].kind != "model", t[0].file)):
        if m.kind == "model":
            visit(m.name)
    ordered = [by_name[k] for k in done]
    ordered += [t for t in sorted(items, key=lambda t: t[0].file) if t[0].kind == "exit"]
    return ordered, deps


def build_lineage(project: Project) -> Lineage:
    result = Lineage()
    items = []
    for d, is_exit in ((project.models_dir, False), (project.exits_dir, True)):
        if not d.exists():
            continue
        for path in sorted(d.rglob("*.sql")):
            parsed = _parse_file(path, project, is_exit, result.problems)
            if parsed:
                items.append(parsed)

    ordered, deps = _order(items)
    schema = project.schema()
    for model, stmt, query in ordered:
        model.reads = sorted(set(deps.get(model.name, [])))
        nested = _nested(schema)
        try:
            q = qualify(query.copy(), schema=nested, dialect=project.dialect,
                        validate_qualify_columns=False, quote_identifiers=False)
        except Exception as e:  # noqa: BLE001 - report and keep going
            result.problems.append(Problem(model.file, f"qualify failed: {e}"))
            continue
        cols: list[str] = []
        for p in q.selects:
            name = p.alias_or_name
            if name and name != "*" and name not in cols:
                cols.append(name)
        model.columns = cols
        for col in cols:
            try:
                root = lineage(col, query, schema=nested, dialect=project.dialect)
            except Exception as e:  # noqa: BLE001
                result.problems.append(Problem(model.file, f"lineage for {col!r} failed: {e}"))
                continue
            line = _min_line(root.expression) or model.line
            seen: set[tuple] = set()
            for path in _paths(root):
                leaf = path[-1]
                if not isinstance(leaf.source, exp.Table) or len(path) < 2:
                    continue
                src_col = leaf.name.rpartition(".")[2]
                if src_col == "*":
                    continue
                src = f"{_name(leaf.source)}.{src_col.lower()}"
                mask = None
                for parent, child in zip(path, path[1:]):
                    mask = _masker_between(parent, child, project.maskers)
                    if mask:
                        break
                dst = model.name if model.kind == "exit" else f"{model.name}.{col.lower()}"
                key = (src, dst, col, bool(mask))
                if key in seen:
                    continue
                seen.add(key)
                expr = root.expression.sql(dialect=project.dialect)
                model.edges.append(Edge(
                    src=src, dst=dst, dst_column=col.lower(), file=model.file, line=line,
                    expr=expr, masked=bool(mask),
                    method=mask[0] if mask else None, function=mask[1] if mask else None,
                    mask_line=(mask[2] or line) if mask else None,
                ))
        order = {c.lower(): i for i, c in enumerate(cols)}
        model.edges.sort(key=lambda e: (order.get(e.dst_column, 0), e.src, e.masked))
        if model.kind == "model":
            schema[model.name] = {c.lower(): "text" for c in cols}
        result.models.append(model)
    return result
