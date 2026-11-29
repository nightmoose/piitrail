# Checking pull requests

`piitrail diff` builds a throwaway Relate graph for two versions of your project and compares their leak lists. A leak is identified by (exit, exit column, PII source), so moving SQL around doesn't count as a change; a new path for raw data to leave does.

```bash
piitrail diff origin/main            # base ref vs your working tree (uncommitted changes included)
piitrail diff origin/main HEAD       # two refs
piitrail diff origin/main HEAD --markdown   # a summary table for a PR comment or job summary
piitrail diff origin/main HEAD --check      # exit 1 if HEAD adds a leak
```

Exit codes: `0` no new leaks, `1` new leaks with `--check`, `2` the diff could not run (bad ref, no `piitrail.yaml` at that ref).

Fixed leaks are listed too, and never fail the check.

## GitHub Actions

[`pr-check.workflow.yml`](pr-check.workflow.yml) is a ready-to-copy workflow. It writes the markdown summary to the job summary and fails the job when the PR adds a leak. It needs only `contents: read`. Copy it to `.github/workflows/` in the repository you want to check. This repository's own test workflow is `.github/workflows/tests.yml`.

Example summary for a PR that adds an LLM prompt reading the churn table:

> ### PII Trail
>
> **1 new leak(s)** of raw personal data:
>
> | exit | column | PII | from | first hop |
> |---|---|---|---|---|
> | `churn_slack` | `email` | email | `raw.stripe_customers.email` | `sql/staging/stg_customers.sql:5` |
