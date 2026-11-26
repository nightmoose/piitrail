import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "demo" / "acme"


@pytest.fixture
def demo_copy(tmp_path):
    """A throwaway copy of the Acme demo project (without its committed store)."""
    dst = tmp_path / "acme"
    shutil.copytree(DEMO, dst, ignore=shutil.ignore_patterns("graph"))
    return dst


def write_project(root: Path, models: dict[str, str], exits: dict[str, str],
                  contract_fields: list[dict], table: str = "raw.people") -> Path:
    """Write a tiny project: one contract, some model and exit SQL files."""
    import yaml

    (root / "contracts").mkdir(parents=True)
    (root / "sql").mkdir()
    (root / "exits").mkdir()
    (root / "contracts" / "people.yaml").write_text(yaml.safe_dump(
        {"version": "1.0", "name": "people", "ontology": {"entities": contract_fields}},
        sort_keys=False))
    (root / "piitrail.yaml").write_text(yaml.safe_dump(
        {"dialect": "duckdb", "models": "sql", "exits": "exits",
         "sources": [{"contract": "contracts/people.yaml", "table": table}]}))
    for name, sql in models.items():
        (root / "sql" / name).write_text(sql)
    for name, sql in exits.items():
        (root / "exits" / name).write_text(sql)
    return root
