"""piitrail command line: build, leaks, trace."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__, graph
from .lineage import build_lineage
from .project import load_project

DEFAULT_PROJECT = "demo/acme"


def _store(args) -> Path:
    if args.store:
        return Path(args.store)
    return Path(args.project) / "graph"


def cmd_build(args) -> int:
    project = load_project(args.project)
    lin = build_lineage(project)
    store = _store(args)
    stats = graph.build_store(project, lin, store)
    if args.json:
        print(json.dumps({"store": str(store), **stats,
                          "problems": [p.__dict__ for p in lin.problems]}, indent=2))
        return 0
    print(f"Built Relate store {store}/")
    print(f"  {stats['tables']} tables, {stats['columns']} columns, {stats['pii_fields']} PII fields "
          f"from {len(project.sources)} contracts")
    print(f"  {stats['flows']} column flows, {stats['redactions']} masking steps, {stats['exits']} exits")
    for p in lin.problems:
        print(f"  unparsed: {p.file}: {p.detail}")
    return 0


def _hop_lines(row: dict) -> list[str]:
    names = [row["source"], *row["via"], f"exit {row['exit']}.{row['exit_column']}"]
    out = [f"      {names[0]}"]
    width = max(len(n) for n in names[1:]) + 3
    for name, hop in zip(names[1:], row["hops"]):
        out.append(f"   -> {name:<{width}} {hop['file']}:{hop['line']}   {hop['expr']}")
    return out


def cmd_leaks(args) -> int:
    db = graph.connect(_store(args))
    rows = graph.leaks(db)
    safe = graph.masked_exits(db) if not args.json else []
    if args.json:
        print(json.dumps(rows, indent=2))
        return 1 if (rows and args.check) else 0
    if not rows:
        print("No leaks: every path from a PII field to an exit is masked.")
    else:
        exits = sorted({r["exit"] for r in rows})
        print(f"{len(exits)} exit(s) receive raw personal data ({len(rows)} unmasked path(s)):\n")
        for name in exits:
            group = [r for r in rows if r["exit"] == name]
            print(f"LEAK  {name}  [{group[0]['kind']}]  {group[0]['exit_file']}")
            for r in group:
                print(f"  {r['exit_column']}  <-  {r['pii']} from {r['source']} "
                      f"(contract {r['contract']})")
                print("\n".join(_hop_lines(r)))
            print()
    if safe:
        leaking = {(r["exit"], r["exit_column"]) for r in rows}
        shown = [s for s in safe if (s["exit"], s["exit_column"]) not in leaking]
        if shown:
            print("Masked before leaving:")
            for s in shown:
                print(f"  ok    {s['exit']}.{s['exit_column']}  <-  {s['source']}  "
                      f"(masked by {s['masked_by']})")
    return 1 if (rows and args.check) else 0


def cmd_trace(args) -> int:
    db = graph.connect(_store(args))
    try:
        result = graph.trace(db, args.target)
    except KeyError as e:
        print(str(e).strip("'\""), file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, indent=2))
        return 0
    if result["mode"] == "exit":
        ups = result["upstream"]
        print(f"exit {result['target']}: {len(ups)} PII path(s) feed it")
        for u in sorted(ups, key=lambda r: (r["masked"], r["column"], r["source"])):
            state = f"masked by {u['masked_by']}" if u["masked"] else "RAW"
            print(f"  {u['column']:<16} <- {u['source']:<34} {state}")
            print(f"  {'':16}    via {' -> '.join(u['via']) or '(direct)'}")
        return 0
    label = f" ({result['pii']}, contract {result['contract']})" if result["pii"] else ""
    print(f"{result['target']}{label}")
    best: dict[str, dict] = {}
    for d in result["downstream"]:
        cur = best.get(d["target"] + "." + (d["column"] or ""))
        # a target is raw if ANY path to it is unmasked
        if cur is None or (cur["masked"] and not d["masked"]) or \
                (cur["masked"] == d["masked"] and d["hops"] < cur["hops"]):
            best[d["target"] + "." + (d["column"] or "")] = d
    if best:
        print("  reaches (hops, target, file:line, state):")
        for d in sorted(best.values(), key=lambda r: (r["hops"], r["target"])):
            name = f"exit {d['target']}.{d['column']} [{d['exit_kind']}]" if d["exit_kind"] else d["target"]
            state = f"masked by {d['masked_by']}" if d["masked"] else "raw"
            print(f"    {d['hops']:>2}  {name:<48} {d['at']:<46} {state}")
    else:
        print("  reaches: nothing downstream")
    if result["upstream"]:
        print("  carries PII from:")
        for u in result["upstream"]:
            state = f"masked by {u['masked_by']}" if u["masked"] else "raw"
            print(f"    {u['source']} ({u['pii']}), {state}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="piitrail", description=(
        "Find every path where raw personal data leaves a pipeline unmasked, "
        "using a local Relate graph built from SQL and data contracts."))
    ap.add_argument("--version", action="version", version=f"piitrail {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--project", default=DEFAULT_PROJECT,
                       help=f"project folder with piitrail.yaml (default {DEFAULT_PROJECT})")
        p.add_argument("--store", help="Relate store directory (default <project>/graph)")
        p.add_argument("--json", action="store_true", help="machine-readable output")

    p = sub.add_parser("build", help="parse SQL and contracts, write the Relate store")
    common(p)
    p.set_defaults(func=cmd_build)
    p = sub.add_parser("leaks", help="list unmasked paths from PII fields to exits")
    common(p)
    p.add_argument("--check", action="store_true", help="exit 1 if any leak is found (for CI)")
    p.set_defaults(func=cmd_leaks)
    p = sub.add_parser("trace", help="where a column goes, or what PII feeds an exit")
    common(p)
    p.add_argument("target", help="schema.table.column, or exit:<name>")
    p.set_defaults(func=cmd_trace)

    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except FileNotFoundError as e:
        print(str(e), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
