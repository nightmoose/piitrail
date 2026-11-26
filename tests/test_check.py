import json
import shutil
import subprocess

import pytest

from piitrail import check
from piitrail.cli import main

from conftest import DEMO

LEAK_SQL = "SELECT customer_id, email, churn_score\nFROM mart.churn_risk;\n"
SAFE_SQL = "SELECT customer_id, sha256(email) AS email_hash, churn_score\nFROM mart.churn_risk;\n"


def git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    """A git repo whose project lives in a subfolder, like this one."""
    root = tmp_path / "repo"
    shutil.copytree(DEMO, root / "pipelines" / "acme")
    git(root, "init", "-q", "-b", "main")
    git(root, "-c", "user.name=t", "-c", "user.email=t@example.com", "add", "-A")
    git(root, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "base")
    return root


def commit(root, msg):
    git(root, "-c", "user.name=t", "-c", "user.email=t@example.com", "add", "-A")
    git(root, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", msg)


def test_compare_keys_on_exit_column_and_source():
    a = {"exit": "x", "exit_column": "email", "source": "raw.t.email"}
    b = {"exit": "y", "exit_column": "name", "source": "raw.t.name"}
    d = check.compare([a, a], [a, b])
    assert d.added == [b] and d.removed == [] and d.unchanged == [a]


def test_diff_between_refs_reports_new_and_fixed(repo):
    project = repo / "pipelines" / "acme"
    (project / "exits" / "churn_slack.sql").write_text("-- exit: kind=llm_prompt\n" + LEAK_SQL)
    partner = project / "exits" / "partner_churn_csv.sql"
    partner.write_text(partner.read_text().replace("    first_name,\n", ""))
    commit(repo, "add slack prompt, drop first_name from partner csv")

    result = check.diff_refs(project, "HEAD~1", "HEAD")
    assert [(r["exit"], r["exit_column"]) for r in result["added"]] == [("churn_slack", "email")]
    assert [(r["exit"], r["exit_column"]) for r in result["removed"]] == [("partner_churn_csv", "first_name")]
    assert len(result["unchanged"]) == 3

    # CLI: --check fails only when something new leaks.
    assert main(["diff", "--project", str(project), "HEAD~1", "HEAD", "--check"]) == 1
    assert main(["diff", "--project", str(project), "HEAD", "HEAD", "--check"]) == 0
    assert main(["diff", "--project", str(project), "nope-ref", "HEAD"]) == 2


def test_diff_against_working_tree_and_markdown(repo, capsys):
    project = repo / "pipelines" / "acme"
    (project / "exits" / "churn_safe.sql").write_text("-- exit: kind=csv_export\n" + SAFE_SQL)
    assert main(["diff", "--project", str(project), "HEAD", "--check"]) == 0
    (project / "exits" / "churn_slack.sql").write_text("-- exit: kind=llm_prompt\n" + LEAK_SQL)
    capsys.readouterr()
    assert main(["diff", "--project", str(project), "HEAD", "--markdown", "--check"]) == 1
    md = capsys.readouterr().out
    assert "**1 new leak(s)**" in md and "`churn_slack`" in md
    assert "`sql/staging/stg_customers.sql:5`" in md


def test_preflight_exit_model_and_replacement(tmp_path):
    project = tmp_path / "acme"
    shutil.copytree(DEMO, project)
    r = check.preflight(project, LEAK_SQL, name="churn_slack", kind="llm_prompt")
    assert r["would_leak"] and r["as"] == "exit" and r["file"] == "exits/churn_slack.sql"
    assert [(x["exit_column"], x["source"]) for x in r["added"]] == [("email", "raw.stripe_customers.email")]
    assert "sha256" in r["advice"][0]
    assert not check.preflight(project, SAFE_SQL, name="churn_safe")["would_leak"]

    # A model alone never leaks (it is not an exit), so it reports no new leaks.
    model = "CREATE TABLE mart.emails AS SELECT email FROM int.customer_identity;"
    assert check.preflight(project, model)["as"] == "model"
    assert not check.preflight(project, model)["would_leak"]

    # Replacing an existing exit with a masked version reports the leaks it fixes.
    fixed = "-- exit: kind=csv_export\nSELECT customer_id, sha256(email) AS email_hash, churn_score FROM mart.churn_risk;"
    r = check.preflight(project, fixed, name="partner_churn_csv")
    assert r["replaced_existing"] and not r["would_leak"]
    assert {x["exit_column"] for x in r["removed"]} == {"email", "first_name"}
    # The project itself was not touched.
    assert "first_name" in (project / "exits" / "partner_churn_csv.sql").read_text()


def test_preflight_cli(tmp_path, capsys):
    f = tmp_path / "churn_slack.sql"
    f.write_text(LEAK_SQL)
    assert main(["preflight", "--project", str(DEMO), str(f), "--kind", "llm_prompt", "--check"]) == 1
    capsys.readouterr()
    assert main(["preflight", "--project", str(DEMO), str(f), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["would_leak"] is True
