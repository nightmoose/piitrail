import re

from piitrail.cli import main
from piitrail.view import collect, edge_key, render

from conftest import DEMO


def test_edges_are_classified_leak_masked_or_plain():
    data = collect(DEMO / "graph")
    state = {e["key"]: e["state"] for e in data["edges"]}
    # On the path into the LLM reply prompt: red all the way.
    assert state[edge_key("raw.support_tickets.body", "stg.tickets.body", "body")] == "leak"
    assert state[edge_key("mart.ticket_context.body", "exit:support_reply_prompt", "body")] == "leak"
    # The redacted branch is green.
    assert state[edge_key("mart.ticket_context.body", "mart.ticket_context_safe.body_redacted",
                          "body_redacted")] == "masked"
    assert state[edge_key("mart.ticket_context_safe.body_redacted", "exit:triage_prompt",
                          "body_redacted")] == "masked"
    # No PII at all: grey.
    assert state[edge_key("mart.revenue_daily.revenue", "exit:finance_dashboard", "revenue")] == "plain"
    nodes = {n["id"]: n for n in data["nodes"]}
    assert nodes["exit:partner_churn_csv"]["state"] == "leak"
    assert nodes["exit:partner_churn_csv"]["exit_kind"] == "csv_export"
    assert nodes["exit:ads_audience_sync"]["state"] == "masked"
    assert nodes["exit:finance_dashboard"]["state"] == "plain"
    assert len(data["leaks"]) == 4
    # Every edge carries what the hover shows.
    assert all(e["file"] and e["line"] for e in data["edges"])


def test_rendered_page_is_self_contained():
    html = render(collect(DEMO / "graph"))
    assert "__DATA__" not in html and "__TITLE__" not in html
    assert not re.search(r"""(src|href)\s*=\s*["']https?://""", html)   # no external assets
    assert "<script src" not in html
    assert "support_reply_prompt" in html


def test_committed_view_is_current(tmp_path):
    out = tmp_path / "view.html"
    assert main(["view", "--project", str(DEMO), "--out", str(out)]) == 0
    committed = (DEMO / "view.html").read_text()
    fresh = out.read_text()
    assert fresh == committed, "run `piitrail view` and commit demo/acme/view.html"
