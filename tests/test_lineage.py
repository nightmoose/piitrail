from piitrail.lineage import build_lineage
from piitrail.project import load_project

from conftest import write_project

FIELDS = [
    {"name": "id", "type": "string"},
    {"name": "email", "type": "string", "format": "email"},
    {"name": "first_name", "type": "string"},
    {"name": "phone", "type": "string"},
    {"name": "notes", "type": "string", "pii": "free_text"},
]


def edges(tmp_path, models, exits=None):
    root = write_project(tmp_path / "p", models, exits or {}, FIELDS)
    lin = build_lineage(load_project(root))
    return lin, {(e.src, e.dst, e.dst_column): e for e in lin.edges}


def test_hash_redact_truncate_and_count_are_masking(tmp_path):
    lin, e = edges(tmp_path, {"m.sql": """CREATE TABLE stg.m AS
SELECT
  id,
  sha256(email) AS email_hash,
  regexp_replace(phone, '[0-9]', '#', 'g') AS phone_masked,
  left(first_name, 1) AS initial,
  count(notes) AS n_notes,
  lower(email) AS email
FROM raw.people GROUP BY ALL;
"""})
    assert not lin.problems
    h = e[("raw.people.email", "stg.m.email_hash", "email_hash")]
    assert h.masked and h.function == "sha2" and h.method == "hash" and h.mask_line == 4
    assert e[("raw.people.phone", "stg.m.phone_masked", "phone_masked")].method == "redact"
    assert e[("raw.people.first_name", "stg.m.initial", "initial")].method == "truncate"
    assert e[("raw.people.notes", "stg.m.n_notes", "n_notes")].method == "aggregate"
    plain = e[("raw.people.email", "stg.m.email", "email")]
    assert not plain.masked and plain.line == 8 and plain.file == "sql/m.sql"


def test_cte_star_and_multi_source_columns(tmp_path):
    lin, e = edges(tmp_path, {
        "a.sql": """CREATE TABLE stg.a AS
WITH x AS (SELECT id, email, phone FROM raw.people)
SELECT x.id, x.email, coalesce(x.phone, x.email) AS contact FROM x;
""",
        "b.sql": "CREATE TABLE mart.b AS\nSELECT * FROM stg.a;\n",
    })
    assert not lin.problems
    assert ("raw.people.email", "stg.a.email", "email") in e          # through the CTE
    assert ("raw.people.phone", "stg.a.contact", "contact") in e      # both coalesce inputs
    assert ("raw.people.email", "stg.a.contact", "contact") in e
    assert ("stg.a.email", "mart.b.email", "email") in e              # SELECT * expanded
    assert {m.name for m in lin.models} == {"stg.a", "mart.b"}


def test_models_are_ordered_by_dependency_not_filename(tmp_path):
    # "a_mart.sql" sorts before "z_stg.sql" but depends on it.
    lin, e = edges(tmp_path, {
        "a_mart.sql": "CREATE TABLE mart.m AS SELECT email FROM stg.s;",
        "z_stg.sql": "CREATE TABLE stg.s AS SELECT email FROM raw.people;",
    })
    assert [m.name for m in lin.models] == ["stg.s", "mart.m"]
    assert ("stg.s.email", "mart.m.email", "email") in e


def test_exit_header_and_masking_inside_the_exit(tmp_path):
    lin, e = edges(tmp_path,
                   {"s.sql": "CREATE TABLE stg.s AS SELECT email, notes FROM raw.people;"},
                   {"push.sql": "-- exit: kind=reverse_etl\nSELECT md5(email) AS k, notes\nFROM stg.s;\n"})
    ex = next(m for m in lin.models if m.kind == "exit")
    assert (ex.name, ex.exit_kind) == ("push", "reverse_etl")
    assert e[("stg.s.email", "push", "k")].masked
    assert not e[("stg.s.notes", "push", "notes")].masked


def test_bad_sql_is_reported_not_fatal(tmp_path):
    lin, e = edges(tmp_path, {
        "ok.sql": "CREATE TABLE stg.ok AS SELECT email FROM raw.people;",
        "bad.sql": "CREATE TABLE stg.bad AS SELEC email FRM raw.people;",
        "view.sql": "CREATE VIEW stg.v AS SELECT 1 AS one;",
    })
    assert ("raw.people.email", "stg.ok.email", "email") in e
    files = sorted(p.file for p in lin.problems)
    assert "sql/bad.sql" in files
