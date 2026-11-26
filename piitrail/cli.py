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


def _leak_line(r: dict) -> str:
    hops = " -> ".join([r["source"], *r["via"], f"exit {r['exit']}.{r['exit_column']}"])
    return f"{r['exit']}.{r['exit_column']} <- {r['pii']} from {r['source']}\n      {hops}"


def cmd_diff(args) -> int:
    from . import check

    try:
        result = check.diff_refs(args.project, args.base, args.head)
    except (RuntimeError, FileNotFoundError) as e:
        print(f"diff failed: {e}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, indent=2))
    elif args.markdown:
        print(_diff_markdown(result))
    else:
        head = "working tree" if args.head == check.WORKTREE else args.head
        print(f"PII leaks, {args.base} -> {head}: {len(result['added'])} new, "
              f"{len(result['removed'])} fixed, {len(result['unchanged'])} unchanged")
        for r in result["added"]:
            print(f"  NEW    {_leak_line(r)}")
        for r in result["removed"]:
            print(f"  FIXED  {_leak_line(r)}")
        for side in ("base", "head"):
            for p in result["problems"][side]:
                print(f"  unparsed ({side}): {p['file']}: {p['detail']}")
    return 1 if (args.check and result["added"]) else 0


def _diff_markdown(result: dict) -> str:
    lines = ["### PII Trail", ""]
    if not result["added"] and not result["removed"]:
        lines.append(f"No change in PII leaks ({len(result['unchanged'])} existing).")
    if result["added"]:
        lines += [f"**{len(result['added'])} new leak(s)** of raw personal data:", "",
                  "| exit | column | PII | from | first hop |", "|---|---|---|---|---|"]
        for r in result["added"]:
            h = r["hops"][0]
            lines.append(f"| `{r['exit']}` | `{r['exit_column']}` | {r['pii']} | `{r['source']}` "
                         f"| `{h['file']}:{h['line']}` |")
        lines.append("")
    if result["removed"]:
        lines.append(f"{len(result['removed'])} leak(s) fixed: " + ", ".join(
            f"`{r['exit']}.{r['exit_column']}`" for r in result["removed"]))
    return "\n".join(lines)


def cmd_preflight(args) -> int:
    from . import check

    sql = Path(args.file).read_text() if args.file != "-" else sys.stdin.read()
    name = args.name or (Path(args.file).stem if args.file != "-" else None)
    result = check.preflight(args.project, sql, name, args.kind)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        verdict = "WOULD LEAK" if result["would_leak"] else "ok, no new leaks"
        print(f"{result['file']} (as {result['as']}): {verdict}")
        for r in result["added"]:
            print(f"  NEW    {_leak_line(r)}")
        for r in result["removed"]:
            print(f"  FIXED  {_leak_line(r)}")
        for tip in result["advice"] or []:
            print(f"  fix:   {tip}")
        for p in result["problems"]:
            print(f"  unparsed: {p['file']}: {p['detail']}")
    return 1 if (args.check and result["would_leak"]) else 0


def cmd_view(args) -> int:
    import webbrowser

    from .view import write_view

    out = Path(args.out) if args.out else Path(args.project) / "view.html"
    write_view(_store(args), out, title=f"PII Trail: {Path(args.project).resolve().name}")
    print(f"Wrote {out} (a single HTML file; open it in any browser, no server needed)")
    if args.open:
        webbrowser.open(out.resolve().as_uri())
    return 0


def cmd_mcp(args) -> int:
    from .mcp_server import serve

    serve(args.project, args.store)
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

    p = sub.add_parser("diff", help="new and fixed leaks between two git refs")
    p.add_argument("--project", default=DEFAULT_PROJECT)
    p.add_argument("base", help="git ref to compare from, e.g. origin/main")
    p.add_argument("head", nargs="?", default="WORKTREE",
                   help="git ref to compare to (default: the working tree, uncommitted changes included)")
    fmt = p.add_mutually_exclusive_group()
    fmt.add_argument("--json", action="store_true")
    fmt.add_argument("--markdown", action="store_true", help="a PR-comment-ready summary")
    p.add_argument("--check", action="store_true", help="exit 1 if head adds a leak")
    p.set_defaults(func=cmd_diff)

    p = sub.add_parser("preflight", help="would adding this SQL file create a leak?")
    p.add_argument("--project", default=DEFAULT_PROJECT)
    p.add_argument("file", help="SQL file (a SELECT exit or a CREATE TABLE model), or - for stdin")
    p.add_argument("--name", help="file name to use in the project (default: the file's own name)")
    p.add_argument("--kind", default="unknown", help="exit kind for a plain SELECT")
    p.add_argument("--json", action="store_true")
    p.add_argument("--check", action="store_true", help="exit 1 if it would leak")
    p.set_defaults(func=cmd_preflight)

    p = sub.add_parser("view", help="write a standalone HTML graph view (leaks red, masked green)")
    p.add_argument("--project", default=DEFAULT_PROJECT)
    p.add_argument("--store", help="Relate store (default <project>/graph)")
    p.add_argument("--out", help="output file (default <project>/view.html)")
    p.add_argument("--open", action="store_true", help="open it in the default browser")
    p.set_defaults(func=cmd_view)

    p = sub.add_parser("mcp", help="run the MCP server on stdio for coding agents")
    p.add_argument("--project", default=DEFAULT_PROJECT)
    p.add_argument("--store", help="Relate store (default <project>/graph)")
    p.set_defaults(func=cmd_mcp)

    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except FileNotFoundError as e:
        print(str(e), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
