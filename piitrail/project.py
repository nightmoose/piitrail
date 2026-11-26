"""Load a PII Trail project: the project file, contracts and their PII fields."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

# Field names that are personal data even when the contract gives no format.
# Matched against the normalized (snake_case) field name.
NAME_RULES: list[tuple[str, str]] = [
    (r"(^|_)e?mail(_address)?$", "email"),
    (r"(^|_)(phone|mobile|tel)(_number)?$", "phone"),
    (r"^(first|last|full|given|family|sur)_?name$", "name"),
    (r"^(firstname|lastname|fullname)$", "name"),
    (r"^(customer|billing|shipping|contact)_name$", "name"),
    (r"(^|_)(address|address_?line_?[12]|street)$", "address"),
    (r"(^|_)(postal_code|zip|zipcode)$", "address"),
    (r"(^|_)(ssn|tax_id|national_id|passport)(_number)?$", "government_id"),
    (r"(^|_)(dob|date_of_birth|birth_date|birthday)$", "birth_date"),
    (r"(^|_)ip(_address)?$", "ip_address"),
]
FORMAT_RULES = {"email": "email", "phone": "phone", "ipv4": "ip_address", "ipv6": "ip_address"}

DEFAULT_MASKERS = {
    # hashing
    "sha": "hash", "sha1": "hash", "sha2": "hash", "sha256": "hash", "sha512": "hash",
    "md5": "hash", "hash": "hash", "xxhash64": "hash",
    # redaction / masking
    "regexp_replace": "redact", "mask": "mask", "redact": "redact", "tokenize": "tokenize",
    # truncation
    "left": "truncate", "substring": "truncate", "substr": "truncate",
    # aggregates that never return the underlying value
    "count": "aggregate", "approx_distinct": "aggregate", "approx_count_distinct": "aggregate",
}


def normalize(name: str) -> str:
    """Contract field name -> SQL column name ("Created at" -> "created_at")."""
    s = re.sub(r"[^0-9a-zA-Z]+", "_", name.strip()).strip("_")
    return s.lower()


def pii_kind(field_name: str, spec: dict) -> str | None:
    hint = spec.get("pii")
    if hint is False:
        return None
    if isinstance(hint, str):
        return hint
    if hint is True:
        return "personal"
    fmt = spec.get("format")
    if fmt in FORMAT_RULES:
        return FORMAT_RULES[fmt]
    norm = normalize(field_name)
    for pattern, kind in NAME_RULES:
        if re.search(pattern, norm):
            return kind
    return None


@dataclass
class ContractField:
    name: str          # as written in the contract
    column: str        # normalized SQL column name
    type: str
    pii: str | None
    line: int


@dataclass
class Source:
    contract_name: str
    contract_file: str  # relative to project root
    table: str
    fields: list[ContractField]


@dataclass
class Project:
    root: Path
    dialect: str
    models_dir: Path
    exits_dir: Path
    sources: list[Source]
    maskers: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_MASKERS))

    def rel(self, path: Path) -> str:
        return path.resolve().relative_to(self.root.resolve()).as_posix()

    def schema(self) -> dict[str, dict[str, str]]:
        """Raw table schemas, from the contracts: {"raw.table": {"col": "type"}}."""
        return {s.table: {f.column: f.type for f in s.fields} for s in self.sources}


def _field_lines(text: str) -> dict[str, int]:
    lines: dict[str, int] = {}
    for i, line in enumerate(text.splitlines(), start=1):
        m = re.match(r"\s*-\s*name:\s*[\"']?(.+?)[\"']?\s*$", line)
        if m and m.group(1) not in lines:
            lines[m.group(1)] = i
    return lines


def load_contract(path: Path) -> tuple[str, list[ContractField]]:
    text = path.read_text()
    doc = yaml.safe_load(text)
    lines = _field_lines(text)
    fields = []
    for spec in (doc.get("ontology") or {}).get("entities") or []:
        name = str(spec["name"])
        fields.append(ContractField(
            name=name,
            column=normalize(name),
            type=str(spec.get("type", "string")),
            pii=pii_kind(name, spec),
            line=lines.get(name, 1),
        ))
    return str(doc.get("name", path.stem)), fields


def load_project(root: str | Path) -> Project:
    root = Path(root)
    cfg_path = root / "piitrail.yaml"
    cfg = yaml.safe_load(cfg_path.read_text()) or {}
    sources = []
    for s in cfg.get("sources") or []:
        cpath = root / s["contract"]
        name, fields = load_contract(cpath)
        # Per-source overrides: {"Field Name": "kind"} marks PII, {"Field Name": false} clears it.
        overrides = {normalize(k): v for k, v in (s.get("pii") or {}).items()}
        for f in fields:
            if f.column in overrides:
                v = overrides[f.column]
                f.pii = None if v is False else ("personal" if v is True else str(v))
        sources.append(Source(name, cpath.relative_to(root).as_posix(), s["table"].lower(), fields))
    maskers = dict(DEFAULT_MASKERS)
    for k, v in (cfg.get("masking_functions") or {}).items():
        maskers[k.lower()] = v
    return Project(
        root=root,
        dialect=cfg.get("dialect", "duckdb"),
        models_dir=root / cfg.get("models", "sql"),
        exits_dir=root / cfg.get("exits", "exits"),
        sources=sources,
        maskers=maskers,
    )
