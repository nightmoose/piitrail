"""Compare leak sets: between git refs (`diff`) and for proposed SQL (`preflight`).

Both work the same way: build a throwaway Relate store for each version of
the project, run the leak traversal in each, and compare the results.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tarfile
import tempfile
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path

from . import graph
from .lineage import build_lineage
from .project import load_project

WORKTREE = "WORKTREE"


def leak_key(row: dict) -> tuple[str, str, str]:
    return (row["exit"], row["exit_column"], row["source"])


def analyze(project_dir: str | Path, store: str | Path | None = None) -> dict:
    """Build a store for `project_dir` and return its leaks and parser problems."""
    project = load_project(project_dir)
    lin = build_lineage(project)
    tmp = None
    if store is None:
        tmp = tempfile.mkdtemp(prefix="piitrail-store-")
        store = Path(tmp) / "graph"
    try:
        graph.build_store(project, lin, store)
        db = graph.connect(store)
        rows = graph.leaks(db)
        db.close()
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    return {"leaks": rows, "problems": [p.__dict__ for p in lin.problems]}


@dataclass
class LeakDiff:
    added: list[dict] = field(default_factory=list)
    removed: list[dict] = field(default_factory=list)
    unchanged: list[dict] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"added": self.added, "removed": self.removed, "unchanged": self.unchanged}


def compare(base: list[dict], head: list[dict]) -> LeakDiff:
    """Compare two leak lists by (exit, exit column, PII source). One entry per key."""
    def first_by_key(rows):
        out: dict = {}
        for r in rows:
            out.setdefault(leak_key(r), r)
        return out

    b, h = first_by_key(base), first_by_key(head)
    return LeakDiff(
        added=[h[k] for k in sorted(h.keys() - b.keys())],
        removed=[b[k] for k in sorted(b.keys() - h.keys())],
        unchanged=[h[k] for k in sorted(h.keys() & b.keys())],
    )


# --- git ------------------------------------------------------------------------

def _git(args: list[str], cwd: Path) -> bytes:
    res = subprocess.run(["git", *args], cwd=cwd, capture_output=True)
    if res.returncode != 0:
        raise RuntimeError(res.stderr.decode().strip() or f"git {' '.join(args)} failed")
    return res.stdout


def repo_root(path: Path) -> Path:
    return Path(_git(["rev-parse", "--show-toplevel"], path).decode().strip())


def export_project(ref: str, project_dir: Path, dest: Path) -> Path:
    """Write the project folder as it was at `ref` into `dest`; return its path there.

    `WORKTREE` means the files on disk, including uncommitted changes.
    """
    project_dir = project_dir.resolve()
    root = repo_root(project_dir)
    rel = project_dir.relative_to(root).as_posix()
    out = dest / (rel if rel != "." else "")
    if ref == WORKTREE:
        shutil.copytree(project_dir, out, ignore=shutil.ignore_patterns("graph", ".git"))
        return out
    _git(["rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"], root)
    data = _git(["archive", "--format=tar", ref, "--", rel], root)
    with tarfile.open(fileobj=BytesIO(data)) as tar:
        prefix = "" if rel == "." else f"{rel}/"
        members = [m for m in tar.getmembers()
                   if not (m.name == f"{prefix}graph" or m.name.startswith(f"{prefix}graph/"))]
        try:
            tar.extractall(dest, members=members, filter="data")
        except TypeError:  # Python without tarfile extraction filters
            tar.extractall(dest, members=members)
    if not (out / "piitrail.yaml").exists():
        raise FileNotFoundError(f"{rel}/piitrail.yaml does not exist at {ref}")
    return out


def diff_refs(project_dir: str | Path, base: str, head: str = WORKTREE) -> dict:
    project_dir = Path(project_dir)
    with tempfile.TemporaryDirectory(prefix="piitrail-diff-") as tmp:
        tmp = Path(tmp)
        b = analyze(export_project(base, project_dir, tmp / "base"))
        h = analyze(export_project(head, project_dir, tmp / "head"))
    d = compare(b["leaks"], h["leaks"])
    return {"base": base, "head": head, **d.as_dict(),
            "problems": {"base": b["problems"], "head": h["problems"]}}


# --- preflight ------------------------------------------------------------------

_SAFE = re.compile(r"[^a-z0-9_]+")


def preflight(project_dir: str | Path, sql: str, name: str | None = None,
              kind: str = "unknown") -> dict:
    """Would adding `sql` to the project create a leak?

    `sql` is either a model (CREATE TABLE ... AS SELECT) or an exit (a plain
    SELECT, treated as an exit of `kind`). Returns the leaks it would add,
    the leaks it would remove (if it replaces a file), and parser problems.
    """
    project_dir = Path(project_dir)
    project = load_project(project_dir)
    is_model = bool(re.match(r"\s*(--[^\n]*\n\s*)*create\s", sql, re.IGNORECASE))
    name = _SAFE.sub("_", (name or ("proposed_model" if is_model else "proposed_exit")).lower())
    with tempfile.TemporaryDirectory(prefix="piitrail-preflight-") as tmp:
        work = Path(tmp) / "project"
        shutil.copytree(project_dir, work, ignore=shutil.ignore_patterns("graph"))
        base = analyze(work)
        target_dir = work / project.models_dir.relative_to(project.root) if is_model \
            else work / project.exits_dir.relative_to(project.root)
        target_dir.mkdir(parents=True, exist_ok=True)
        text = sql if is_model or "-- exit:" in sql else f"-- exit: kind={kind}\n{sql}"
        if not text.endswith("\n"):
            text += "\n"
        target = target_dir / f"{name}.sql"
        replaced = target.exists()
        target.write_text(text)
        head = analyze(work)
    d = compare(base["leaks"], head["leaks"])
    rel = target.relative_to(work).as_posix()
    new_problems = [p for p in head["problems"] if p not in base["problems"]]
    return {
        "file": rel, "as": "model" if is_model else "exit", "replaced_existing": replaced,
        "would_leak": bool(d.added), "added": d.added, "removed": d.removed,
        "problems": new_problems,
        "advice": _advice(d.added) if d.added else None,
    }


def _advice(added: list[dict]) -> list[str]:
    tips = []
    for r in added:
        col = r["exit_column"]
        if r["pii"] == "email":
            fix = f"select sha256({col}) AS {col}_hash, or read the hashed column from a masked model"
        elif r["pii"] == "free_text":
            fix = f"redact it first, e.g. regexp_replace({col}, '<email pattern>', '[email]', 'g')"
        elif r["pii"] == "phone":
            fix = f"mask it, e.g. regexp_replace({col}, '[0-9]', '#', 'g')"
        elif r["pii"] == "name":
            fix = f"drop {col}, or keep only an initial: left({col}, 1)"
        else:
            fix = f"drop {col} or hash it"
        tips.append(f"{r['exit']}.{col} carries raw {r['pii']} from {r['source']}: {fix}")
    return tips
