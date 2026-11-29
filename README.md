# PII Trail

Where can raw customer data leave your pipeline without being masked?

PII Trail reads your SQL and your data contracts into a local Relate graph. It lists every path from a personal-data field to an exit (a CSV export, a reverse-ETL sync, a dashboard, an LLM prompt) that never passes through hashing, redaction or truncation, with the file and line of every hop. It flags the leaks a pull request adds, and coding agents can ask it "would this export leak?" before they write it.

![PII Trail viewer: leak paths in red, masked paths in green](docs/img/viewer.png)

## Use case

A data engineer, or the coding agent writing their SQL, has to answer "does any export or prompt get unmasked emails, names or ticket text?" before a privacy review. Today that's grep and memory, and the answer is usually several models away from the export itself.

The relationships that matter:
- which contract declares a source field as personal data (`format: email`, a name or phone field, or an explicit `pii:` hint);
- how each column flows into the next, model by model, through CTEs and `SELECT *`;
- which of those flows pass through a masking function (`sha256`, `md5`, `regexp_replace`, `left`, `count`, ...);
- which exits read the result.

## How it uses Relate

- **Mode:** directory (`demo/acme/graph/`), written with Relate's JSON snapshot codec.
- **Why this mode:** the graph is committed to the repo, so anyone can query it without building anything, and a pipeline change shows up as a readable diff of the graph file. Builds are deterministic: the same inputs give the same bytes, and a test checks that the committed store matches a fresh build.
- **What the graph models:**
  - `(:Table)-[:HAS_COLUMN]->(:Column {fqn, pii, contract})`
  - `(:Contract)-[:DECLARES {field, line, pii}]->(:Column)`
  - `(:Column)-[:FLOWS_TO {file, line, expr, masked, function}]->(:Column | :Exit {name, kind})`
  - `(:Redaction {method, function, file, line})-[:APPLIED_AT]->(:Column | :Exit)`
- **The core question is one Cypher traversal**, run in-process through the Python binding:

  ```cypher
  MATCH p = (s:Column)-[:FLOWS_TO*1..25]->(x:Exit)
  WHERE s.pii IS NOT NULL AND ALL(r IN relationships(p) WHERE r.masked = false)
  RETURN s.fqn, x.name, [n IN nodes(p)[1..-1] | n.fqn]
  ```
- **Relate surfaces used:** the embedded Python API (`relate-db`, pinned to 1.3.0) for building and querying; throwaway stores to compare two versions of a pipeline (`diff`, `preflight`); Cypher path queries that classify every edge for the browser view (`view`); and Relate's own MCP server (`relate serve --mcp stdio --read-only`) for free-form Cypher from agents, next to PII Trail's MCP tools.

## Setup and run

Prerequisites: Python 3.10+ and git (tested on 3.10 and 3.13; Relate ships wheels for macOS, Linux and Windows). No server, no account, no API key, no network after install.

Shortcut: `make demo` (creates `.venv`, installs, shows the leaks). `scripts/clean_check.sh` clones the repo into a temp folder and runs everything below from scratch.

```bash
git clone <this repo> && cd piitrail
python -m venv .venv && . .venv/bin/activate
pip install -e '.[dev]'

piitrail leaks                          # reads the committed store: 2 exits leak (4 paths), 3 exits are masked
piitrail trace raw.support_tickets.body # where one PII field goes, hop by hop
piitrail trace exit:ads_audience_sync   # what PII feeds an exit, and where it was masked
piitrail build                          # rebuild demo/acme/graph/ from the SQL and contracts
pytest -q                               # 25 tests
```

What a leak looks like:

```
LEAK  support_reply_prompt  [llm_prompt]  exits/support_reply_prompt.sql
  body  <-  free_text from raw.support_tickets.body (contract acme-support-tickets)
      raw.support_tickets.body
   -> stg.tickets.body                  sql/staging/stg_tickets.sql:7   support_tickets.body AS body
   -> mart.ticket_context.body          sql/mart/mart_ticket_context.sql:6   t.body AS body
   -> exit support_reply_prompt.body    exits/support_reply_prompt.sql:6   ticket_context.body AS body
```

### See it: `view`

```bash
piitrail view            # writes demo/acme/view.html: one file, no server, no external assets
```

Open the file in any browser. Paths where raw PII reaches an exit are red; paths masked on the way are green. Hover a line for its `file:line`, the SQL expression and the masking function; click a node or a sidebar item to follow only its paths. `view.html#node=exit:support_reply_prompt` opens with that exit's paths highlighted. A pre-rendered copy is committed at [demo/acme/view.html](demo/acme/view.html).

### Before you merge: `diff`

```bash
piitrail diff origin/main               # your working tree vs main: new and fixed leaks
piitrail diff origin/main HEAD --check  # exit 1 if HEAD adds a leak (for CI)
piitrail diff origin/main HEAD --markdown
```

See [docs/ci.md](docs/ci.md) and the ready-to-copy workflow in [docs/pr-check.workflow.yml](docs/pr-check.workflow.yml).

### Before you write it: `preflight` and MCP

```bash
echo "SELECT customer_id, email, churn_score FROM mart.churn_risk" \
  | piitrail preflight - --name churn_alert --kind llm_prompt
# exits/churn_alert.sql (as exit): WOULD LEAK
#   NEW    churn_alert.email <- email from raw.stripe_customers.email
#   fix:   ... select sha256(email) AS email_hash, or read the hashed column from a masked model
```

`piitrail mcp --project demo/acme` serves the same check (`preflight`, `leaks`, `trace`) to coding agents over MCP. See [docs/agents.md](docs/agents.md).

### Your own pipeline

Point any command at a folder with `--project path/`:

```
piitrail.yaml          dialect, folders, and which contract describes which raw table
contracts/*.yaml       data contracts (ODCS-style `ontology.entities` with name/type/format)
sql/**/*.sql           models: CREATE TABLE schema.name AS SELECT ...
exits/*.sql            exits: a SELECT with a "-- exit: kind=csv_export" header
```

See `demo/acme/` for a complete example. Statements PII Trail can't parse are reported (and stored as `:Unparsed` nodes), never silently skipped.

## Where the data lives

- Relate store: `demo/acme/graph/`. Open it with `relate.connect("demo/acme/graph", read_only=True)` in Python, or `relate serve --database demo/acme/graph --mcp stdio --read-only`. (Relate uses the `.cypherlite.lock` files in the store to recognise it, so they are committed.)
- Demo inputs: `demo/acme/` (a fictional company; no real data).
- Rendered view of the store: `demo/acme/view.html`.

## Credits and disclosures

- **Reused code and data** (details and commit hashes in [REUSED.md](REUSED.md)): three table-level SQL lineage helpers from the author's earlier MIT project [ghostlog](https://github.com/nightmoose/ghostlog), and three public contract files from the author's MIT [contractgate](https://github.com/nightmoose/contractgate) catalog, copied unchanged. The fictional "Acme" pipeline echoes the demo company in the author's earlier [lineagegate](https://github.com/nightmoose/lineagegate) project; its SQL, contracts and exits were written new for this project, and no lineagegate code or data is included.
- **AI use:** AI coding assistants were used to help write and refactor code, tests and documentation, under the author's direction and review. PII Trail itself uses no AI model or API key at runtime.
- **Third-party libraries:** [Relate](https://github.com/relatedb/relate) (Apache-2.0), [sqlglot](https://github.com/tobymao/sqlglot) (MIT), [PyYAML](https://github.com/yaml/pyyaml) (MIT), pytest (MIT).
- **License:** MIT, see [LICENSE](LICENSE).
