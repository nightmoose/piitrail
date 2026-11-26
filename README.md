# PII Trail

Where can raw customer data leave your pipeline without being masked? PII Trail builds a local Relate graph from your SQL and your data contracts, then lists every path from a personal-data field to an exit (a CSV export, a reverse-ETL sync, an LLM prompt) that never passes through hashing, redaction or truncation, with the file and line of every hop.

> Status: early build. Working today: `build`, `leaks`, `trace` on the bundled Acme demo. Coming: `diff` for pull requests, an MCP preflight for coding agents, a browser viewer.

## Use case

A data engineer, or the coding agent writing their SQL, has to answer "does any export or prompt get unmasked emails, names or ticket text?" before a privacy review. Today that's grep and memory. The relationships that matter are column → column flows across models, which flows pass through a masking function, which contract declared the source field as personal data, and which exits read the result.

## How it uses Relate

- **Mode:** directory (`demo/acme/graph/`), written with Relate's JSON snapshot codec.
- **Why this mode:** the graph is committed to the repo, so judges and reviewers can open it without building anything, and a change to the pipeline shows up as a readable diff of the graph file. A build is deterministic: the same inputs give the same bytes.
- **What the graph models:**
  - `(:Table)-[:HAS_COLUMN]->(:Column {fqn, pii, contract})`
  - `(:Contract)-[:DECLARES {field, line, pii}]->(:Column)`
  - `(:Column)-[:FLOWS_TO {file, line, expr, masked, function}]->(:Column | :Exit {name, kind})`
  - `(:Redaction {method, function, file, line})-[:APPLIED_AT]->(:Column | :Exit)`
- **The core question is one Cypher traversal:**

  ```cypher
  MATCH p = (s:Column)-[:FLOWS_TO*1..25]->(x:Exit)
  WHERE s.pii IS NOT NULL AND ALL(r IN relationships(p) WHERE r.masked = false)
  RETURN s.fqn, x.name, [n IN nodes(p)[1..-1] | n.fqn]
  ```

## Setup and run

Prerequisites: Python 3.10+ on macOS, Linux or Windows. No server, no account, no API key.

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e '.[dev]'
piitrail build                          # parse demo/acme, write demo/acme/graph/
piitrail leaks                          # 2 exits leak, 4 unmasked paths; 3 exits masked correctly
piitrail trace raw.support_tickets.body # where one PII field goes
piitrail trace exit:marketing_export    # what PII feeds one exit, and where it was masked
pytest -q
```

`piitrail leaks --check` exits with status 1 when a leak exists, for CI.

Point it at your own project with `--project path/` (a `piitrail.yaml`, contract YAML files, `CREATE TABLE ... AS SELECT` models and `-- exit: kind=...` SELECT files; see `demo/acme/`).

## Where the data lives

- Relate store: `demo/acme/graph/` (open it read-only with `relate.connect("demo/acme/graph", read_only=True)` or the `relate` CLI).
- Demo inputs: `demo/acme/` (fictional company; no real data).

## Credits

Reused code and data are listed in [REUSED.md](REUSED.md). License: MIT.
