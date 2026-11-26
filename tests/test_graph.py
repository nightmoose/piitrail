import json
import shutil

from piitrail import graph
from piitrail.cli import main
from piitrail.lineage import build_lineage
from piitrail.project import load_project

from conftest import DEMO

EXPECTED_LEAKS = {
    ("partner_churn_csv", "email", "raw.stripe_customers.email"),
    ("partner_churn_csv", "first_name", "raw.hubspot_contacts.firstname"),
    ("support_reply_prompt", "body", "raw.support_tickets.body"),
    ("support_reply_prompt", "first_name", "raw.hubspot_contacts.firstname"),
}


def build(project_dir, store):
    project = load_project(project_dir)
    stats = graph.build_store(project, build_lineage(project), store)
    return stats, graph.connect(store)


def test_demo_leaks_are_exactly_the_planted_ones(demo_copy, tmp_path):
    stats, db = build(demo_copy, tmp_path / "g")
    assert stats["unparsed"] == 0 and stats["dangling_edges"] == 0
    rows = graph.leaks(db)
    assert {(r["exit"], r["exit_column"], r["source"]) for r in rows} == EXPECTED_LEAKS
    body = next(r for r in rows if r["exit_column"] == "body")
    assert body["via"] == ["stg.tickets.body", "mart.ticket_context.body"]
    assert [f"{h['file']}:{h['line']}" for h in body["hops"]] == [
        "sql/staging/stg_tickets.sql:7",
        "sql/mart/mart_ticket_context.sql:6",
        "exits/support_reply_prompt.sql:6",
    ]
    # Every hop's file:line really is that projection.
    for r in rows:
        for h in r["hops"]:
            line = (demo_copy / h["file"]).read_text().splitlines()[h["line"] - 1]
            assert h["expr"].split(" AS ")[-1] in line


def test_masked_exits_name_the_masking_step(demo_copy, tmp_path):
    _, db = build(demo_copy, tmp_path / "g")
    safe = {(r["exit"], r["exit_column"]): r["masked_by"] for r in graph.masked_exits(db)}
    # The ads sync's hash is made inside a CTE, from the Shopify order email.
    assert safe[("ads_audience_sync", "email_hash")] == "sha2 at sql/mart/mart_customer_ltv.sql:5"
    assert safe[("marketing_export", "email_hash")] == \
        "sha2 at sql/intermediate/int_customer_identity_masked.sql:5"
    assert safe[("triage_prompt", "body_redacted")] == \
        "regexp_replace at sql/mart/mart_ticket_context_safe.sql:6"
    assert ("finance_dashboard", "revenue") not in safe


def test_fixing_the_sql_removes_the_leak(demo_copy, tmp_path):
    exit_sql = demo_copy / "exits" / "partner_churn_csv.sql"
    exit_sql.write_text(exit_sql.read_text()
                        .replace("    email,\n", "    sha256(email) AS email_hash,\n")
                        .replace("    first_name,\n", ""))
    _, db = build(demo_copy, tmp_path / "g")
    left = {(r["exit"], r["exit_column"]) for r in graph.leaks(db)}
    assert left == {("support_reply_prompt", "body"), ("support_reply_prompt", "first_name")}


def test_trace_column_and_exit(demo_copy, tmp_path):
    _, db = build(demo_copy, tmp_path / "g")
    t = graph.trace(db, "raw.support_tickets.body")
    reach = {(d["target"], d["column"]): d["masked"] for d in t["downstream"]}
    assert reach[("support_reply_prompt", "body")] is False
    assert reach[("triage_prompt", "body_redacted")] is True
    up = graph.trace(db, "exit:marketing_export")["upstream"]
    assert up and all(u["masked"] for u in up)


def test_build_is_deterministic(demo_copy, tmp_path):
    build(demo_copy, tmp_path / "a")
    build(demo_copy, tmp_path / "b")
    assert (tmp_path / "a" / "graph.json").read_bytes() == (tmp_path / "b" / "graph.json").read_bytes()


def test_committed_store_is_current_and_opens_read_only(tmp_path):
    """The store in the repo must match a fresh build, and open from a plain copy."""
    copy = tmp_path / "committed"
    shutil.copytree(DEMO / "graph", copy)
    db = graph.connect(copy)
    assert {(r["exit"], r["exit_column"], r["source"]) for r in graph.leaks(db)} == EXPECTED_LEAKS
    fresh = tmp_path / "fresh"
    project = load_project(DEMO)
    graph.build_store(project, build_lineage(project), fresh)
    assert json.loads((copy / "graph.json").read_text()) == \
        json.loads((fresh / "graph.json").read_text()), "run `piitrail build` and commit demo/acme/graph"


def test_cli_exit_codes(demo_copy, tmp_path, capsys):
    store = str(tmp_path / "g")
    assert main(["build", "--project", str(demo_copy), "--store", store]) == 0
    assert main(["leaks", "--store", store]) == 0
    assert main(["leaks", "--store", store, "--check"]) == 1
    assert main(["trace", "--store", store, "raw.nope.nope"]) == 2
    assert main(["leaks", "--store", str(tmp_path / "missing")]) == 2
    capsys.readouterr()
    assert main(["leaks", "--store", store, "--json"]) == 0
    assert len(json.loads(capsys.readouterr().out)) == 4
