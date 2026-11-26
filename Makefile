.PHONY: install demo test
install:
	python -m venv .venv && .venv/bin/pip install -q -e '.[dev]'
demo:
	piitrail build && piitrail leaks
test:
	pytest -q
