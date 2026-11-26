# Coding agents: ask before you export

`piitrail mcp` runs a Model Context Protocol server on stdio. It has no dependencies beyond PII Trail itself.

| Tool | Ask it |
|---|---|
| `preflight` | "Would this SQL leak PII?" Pass a plain `SELECT` for a new exit (with `kind`, e.g. `llm_prompt`) or a `CREATE TABLE ... AS SELECT` for a model. Reuse an existing file `name` to test a change to it. Returns the leaks it would add (path and file:line per hop), the leaks it would fix, and how to mask each one. Your project files are never modified: it works on a temporary copy. |
| `leaks` | The current unmasked paths, from the committed Relate store. |
| `trace` | Where a column goes (`raw.support_tickets.body`), or what PII feeds an exit (`exit:ads_audience_sync`). |

## Add it to an agent

Most MCP clients take a command and arguments. From the repository root, after `pip install -e .`:

```json
{
  "mcpServers": {
    "piitrail": {
      "command": "piitrail",
      "args": ["mcp", "--project", "demo/acme"]
    }
  }
}
```

For Claude Code: `claude mcp add piitrail -- piitrail mcp --project demo/acme`.

Then ask, for example: *"Add an export that sends high-risk churn customers with their email to the agency."* The agent should call `preflight` first, see that `email` reaches the exit unmasked from `raw.stripe_customers.email`, and switch to `sha256(email)`.

## Raw Cypher over Relate's own MCP

For free-form questions, Relate's CLI serves the same store over MCP with `read_cypher`, `write_cypher` and `get_schema` tools. Keep it read-only:

```bash
relate serve --database demo/acme/graph --mcp stdio --read-only
```

Example call: `read_cypher` with `{"statement": "MATCH (r:Redaction)-[:APPLIED_AT]->(c) RETURN r.function, coalesce(c.fqn, c.name)"}` lists every masking step and where it applies.

The two fit together: PII Trail's `preflight` answers "what if", and Relate's server answers anything else about the graph as it is.
