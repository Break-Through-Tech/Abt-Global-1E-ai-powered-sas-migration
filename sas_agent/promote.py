"""Promote a k-means that matches SAS into sas_agent/verified/, so later runs can reuse it.

    python -m sas_agent --promote fastclus [--from migrated/program2/program2.py] [--yes]

- Takes fastclus() and kmeans_stars() from a generated script, together with the other
  top-level functions they call and the imports they use, and nothing else.
- Re-checks that code against SAS's stars (fastclus_check); a version that does not
  match every star is refused and nothing is written.
- Shows the module and asks for confirmation (unless --yes), then writes
  verified/fastclus.py and verified/fastclus.json. The JSON records where the code came
  from and a hash of the %kmeans macro it was checked against, so a changed macro can be
  detected.
"""

import ast
import hashlib
import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from . import config
from .fastclus_check import REQUIRED_FUNCTIONS, KmeansReport, check_kmeans_stars, extract_kmeans

VERIFIED_DIR = Path(__file__).resolve().parent / "verified"


class PromotionError(Exception):
    pass


def kmeans_macro_source() -> str:
    """The %kmeans macro from Star_Macros.sas, from %macro kmeans to %mend kmeans;."""
    text = config.MACROS_FILE.read_text(errors="replace")
    m = re.search(r"%macro\s+kmeans\b.*?%mend\s+kmeans\s*;", text, flags=re.IGNORECASE | re.DOTALL)
    if not m:
        raise PromotionError(f"%kmeans macro not found in {config.MACROS_FILE.name}")
    return m.group(0)


def kmeans_macro_hash() -> str:
    """sha256 of the %kmeans macro, ignoring whitespace-only changes."""
    normalized = " ".join(kmeans_macro_source().split())
    return hashlib.sha256(normalized.encode()).hexdigest()


def _names(node: ast.AST) -> set[str]:
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


def build_module(code: str, header: str) -> str:
    """Module text: header docstring, the imports used, and the k-means functions with their helpers."""
    tree = ast.parse(code)
    funcs = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    missing = [f for f in REQUIRED_FUNCTIONS if f not in funcs]
    if missing:
        raise PromotionError(f"the script does not define {', '.join(missing)}()")

    # The required functions plus every top-level function they call, transitively.
    keep, todo = set(), list(REQUIRED_FUNCTIONS)
    while todo:
        name = todo.pop()
        if name not in keep:
            keep.add(name)
            todo += [n for n in _names(funcs[name]) if n in funcs and n not in keep]
    used = set().union(*(_names(funcs[n]) for n in keep))

    parts = [f'"""{header}"""']
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            bound = {(a.asname or a.name).split(".")[0] for a in node.names}
            if bound & used:
                parts.append(ast.get_source_segment(code, node))
    parts.append("")
    for node in tree.body:  # keep the script's order
        if isinstance(node, ast.FunctionDef) and node.name in keep:
            parts.append("\n" + ast.get_source_segment(code, node))
    return "\n".join(parts).rstrip() + "\n"


def _git_head() -> str | None:
    try:
        return subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], cwd=config.REPO_ROOT, capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def prepare(source: Path) -> tuple[str, dict, KmeansReport]:
    """Build and check the module for `source`. Raises PromotionError if it does not match SAS."""
    code = source.read_text()
    try:
        rel = str(source.resolve().relative_to(config.REPO_ROOT))
    except ValueError:
        rel = str(source)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    meta = {
        "source": rel,
        "source_sha256": hashlib.sha256(code.encode()).hexdigest(),
        "model": config.MODEL,
        "repo_commit": _git_head(),
        "promoted_at": now,
        "kmeans_macro_sha256": kmeans_macro_hash(),
    }
    header = (
        "Verified SAS PROC FASTCLUS / %kmeans in Python. Generated, do not edit by hand.\n\n"
        f"Promoted from {rel} on {now} (model {config.MODEL}) by `python -m sas_agent --promote fastclus`.\n"
        "Checked against every star in STAR_2025JUL.csv; provenance and the hash of the %kmeans\n"
        "macro it was checked against are in fastclus.json.\n"
    )
    module = build_module(code, header)
    report = check_kmeans_stars(extract_kmeans(module, "verified/fastclus.py")["kmeans_stars"])
    meta["check"] = report.summary().splitlines()[0]
    if not report.passed:
        raise PromotionError(f"not promoted, it does not match SAS:\n{report.summary()}")
    return module, meta, report


def write(module: str, meta: dict, verified_dir: Path | None = None, source_code: str | None = None) -> Path:
    """Write fastclus.py and fastclus.json, plus a copy of the whole source script.

    The source copy goes to history/fastclus_source_<promoted_at>.py and is named in the
    JSON, so the script the k-means came from survives later runs (migrated/ is git-ignored
    and overwritten).
    """
    verified_dir = verified_dir or VERIFIED_DIR
    verified_dir.mkdir(parents=True, exist_ok=True)
    (verified_dir / "__init__.py").touch()
    if source_code is not None:
        stamp = re.sub(r"[^0-9A-Za-z]", "", meta.get("promoted_at", "")) or "unknown"
        history = verified_dir / "history"
        history.mkdir(exist_ok=True)
        copy = history / f"fastclus_source_{stamp}.py"
        copy.write_text(source_code)
        meta = {**meta, "source_copy": f"history/{copy.name}"}
    (verified_dir / "fastclus.py").write_text(module)
    (verified_dir / "fastclus.json").write_text(json.dumps(meta, indent=2) + "\n")
    return verified_dir / "fastclus.py"


def promote_fastclus(source: Path, *, assume_yes: bool = False, verified_dir: Path | None = None) -> int:
    """CLI entry: returns a process exit code."""
    try:
        module, meta, report = prepare(source)
    except (PromotionError, SyntaxError, OSError) as e:
        print(f"Promotion failed: {e}")
        return 1
    print(module)
    print(report.summary())
    if not assume_yes:
        answer = input(f"\nSave this as {(verified_dir or VERIFIED_DIR) / 'fastclus.py'}? [y/N] ")
        if answer.strip().lower() not in ("y", "yes"):
            print("Not saved.")
            return 1
    path = write(module, meta, verified_dir, source_code=source.read_text())
    print(f"Saved {path} and {path.with_suffix('.json').name}. Commit both to keep them.")
    return 0
