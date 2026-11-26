# Everything runs inside .venv; no global installs.
PY := .venv/bin/python
PIITRAIL := .venv/bin/piitrail

.PHONY: install demo view test clean-check
install:
	python3 -m venv .venv && $(PY) -m pip install -q -e '.[dev]'
demo: install
	$(PIITRAIL) leaks
	$(PIITRAIL) trace exit:support_reply_prompt
view: install
	$(PIITRAIL) view
test: install
	$(PY) -m pytest -q
clean-check:
	scripts/clean_check.sh
