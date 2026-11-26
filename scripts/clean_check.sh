#!/usr/bin/env bash
# Clone this repo into a temporary folder and run what a new user would run.
# Usage: scripts/clean_check.sh [git-ref]   (default: the current branch)
set -euo pipefail
REF="${1:-$(git rev-parse --abbrev-ref HEAD)}"
SRC="$(git rev-parse --show-toplevel)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
echo "== clean clone of $REF into $WORK"
git clone -q --branch "$REF" "file://$SRC" "$WORK/piitrail"
cd "$WORK/piitrail"
python3 -m venv .venv
.venv/bin/pip install -q -e '.[dev]'
P=.venv/bin/piitrail
echo "== leaks from the committed store (no build)"
$P leaks | head -3
echo "== trace"
$P trace exit:support_reply_prompt | head -3
echo "== preflight"
echo "SELECT customer_id, email FROM mart.churn_risk" | $P preflight - --name churn_alert --kind llm_prompt --check && { echo "expected a leak"; exit 1; } || true
echo "== rebuild matches the committed store"
cp -r demo/acme/graph "$WORK/committed"
$P build >/dev/null
cmp demo/acme/graph/graph.json "$WORK/committed/graph.json"
echo "== viewer"
$P view --out "$WORK/view.html" >/dev/null && cmp "$WORK/view.html" demo/acme/view.html
echo "== diff vs itself"
$P diff HEAD --check
echo "== tests"
.venv/bin/python -m pytest -q
test -z "$(git status --porcelain)" || { echo "working tree changed:"; git status --short; exit 1; }
echo "CLEAN CHECK PASSED"
