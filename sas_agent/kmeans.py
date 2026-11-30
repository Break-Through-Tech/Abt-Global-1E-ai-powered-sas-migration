"""Read or write the k-means (PROC FASTCLUS / %kmeans) for programs that use it.

For a program whose SAS source calls %kmeans, the pipeline picks one of two modes before
translating it:

- "reuse": sas_agent/verified/fastclus.py exists, was checked against the current %kmeans
  macro (same hash), and still reproduces every SAS star. The generated script imports
  it (`from fastclus import kmeans_stars`) instead of writing its own k-means.
- "write": no verified module, the macro changed, or the module no longer matches SAS.
  Gemini writes fastclus() / kmeans_stars() itself; once they match every SAS star and the
  program validates, they are saved as the new verified module (the old one is kept in
  verified/history/).

A run that started in "reuse" switches to "write" if the verified module itself breaks
while the script runs (e.g. it fails to import or raises inside fastclus.py).
"""

import json
import re
import shutil

from . import config, promote
from .fastclus_check import check_kmeans_stars, check_script, extract_kmeans

MODULE = "fastclus"  # import name of the verified module inside generated scripts
REUSE, WRITE = "reuse", "write"

_INTERFACE = '''```python
def fastclus(values, seeds, maxiter=1000, converge=0.0, strict=None):
    """One PROC FASTCLUS run on 1-D values. Returns (labels, centers): a 0-based cluster
    index per value, and the final cluster centers in seed order."""

def kmeans_stars(df, score_col="summary_score"):
    """The %kmeans macro for one peer group: quintile-median seeds, a first FASTCLUS pass,
    a second pass with strict=1 seeded by the first, then stars 1-5 by ascending cluster
    mean. Returns a pandas Series of stars aligned to df.index."""
```'''

REUSE_CONTRACT = f"""### K-means (PROC FASTCLUS / %kmeans): use the verified module

The %kmeans macro is already implemented in Python and verified against every SAS star
rating. Do **not** implement k-means yourself. Import it:

```python
from {MODULE} import kmeans_stars
```

The module is importable when the script runs. Its interface:

{_INTERFACE}

- Call `kmeans_stars` once per peer group (`cnt_grp`), as the SAS program calls `%kmeans`.
- Do not define functions named `fastclus` or `kmeans_stars` in the script."""

WRITE_CONTRACT = f"""### K-means (PROC FASTCLUS / %kmeans): implement it

Implement SAS PROC FASTCLUS k-means by hand (seeds, `strict=` handling, and convergence as
SAS does), because library k-means implementations do not reproduce its results. Put the
clustering in exactly these two top-level functions, with these names and parameters:

{_INTERFACE}

- Call `kmeans_stars` once per peer group (`cnt_grp`), as the SAS program calls `%kmeans`.
- Both functions must be self-contained: they may use imports and other top-level
  functions, but not module-level variables, data read by the script, or environment
  variables. They are tested on their own against SAS's star ratings, and once they match
  they are saved and reused by later runs."""


def uses_kmeans(program_id: str) -> bool:
    return bool(re.search(r"%kmeans\b", config.get_program(program_id).path.read_text(errors="replace"), re.I))


def contract_section(mode: str | None) -> str:
    return {REUSE: REUSE_CONTRACT, WRITE: WRITE_CONTRACT}.get(mode, "")


def verified_status() -> tuple[bool, str]:
    """Can the verified module be reused? Returns (ok, reason)."""
    module_path = promote.VERIFIED_DIR / f"{MODULE}.py"
    meta_path = promote.VERIFIED_DIR / f"{MODULE}.json"
    if not module_path.exists() or not meta_path.exists():
        return False, "no verified k-means yet"
    try:
        meta = json.loads(meta_path.read_text())
    except (OSError, json.JSONDecodeError) as e:
        return False, f"unreadable {meta_path.name}: {e}"
    if meta.get("kmeans_macro_sha256") != promote.kmeans_macro_hash():
        return False, "%kmeans in Star_Macros.sas changed since it was verified"
    try:
        report = check_kmeans_stars(extract_kmeans(module_path.read_text(), module_path.name)["kmeans_stars"])
    except Exception as e:  # noqa: BLE001 - a broken module just means "write a new one"
        return False, f"verified module could not be loaded: {type(e).__name__}: {e}"
    if not report.passed:
        return False, f"verified module no longer matches SAS ({report.mismatches} stars differ)"
    return True, f"verified module matches SAS and the %kmeans macro ({meta.get('source', '?')})"


def choose_mode(program_id: str) -> tuple[str | None, str]:
    """(mode, reason) for a program; mode is None when the program doesn't use %kmeans."""
    if not uses_kmeans(program_id):
        return None, ""
    ok, reason = verified_status()
    return (REUSE, reason) if ok else (WRITE, reason)


def verified_module_failed(stderr: str) -> bool:
    """Did a script fail because of the verified module (import error or crash inside it)?"""
    if re.search(rf"(ModuleNotFoundError|ImportError).*\b{MODULE}\b", stderr):
        return True
    return f"{promote.VERIFIED_DIR.name}/{MODULE}.py" in stderr.replace("\\", "/")


def check_written(script) -> tuple[bool, str]:
    """Check the k-means a script wrote itself. Returns (passed, report text)."""
    try:
        report = check_script(script)
    except (ValueError, SyntaxError) as e:
        return False, f"k-means check could not run: {e}"
    return report.passed, report.summary()


def save_written(script) -> str:
    """Save a script's k-means as the verified module, keeping the previous one in history/."""
    module, meta, _ = promote.prepare(script)  # re-checks against SAS; raises if it fails
    old = promote.VERIFIED_DIR / f"{MODULE}.py"
    if old.exists():
        history = promote.VERIFIED_DIR / "history"
        history.mkdir(exist_ok=True)
        try:
            stamp = json.loads(old.with_suffix(".json").read_text()).get("promoted_at", "previous")
        except (OSError, json.JSONDecodeError):
            stamp = "previous"
        stamp = re.sub(r"[^0-9A-Za-z]", "", stamp)
        for suffix in (".py", ".json"):
            if old.with_suffix(suffix).exists():
                shutil.copy(old.with_suffix(suffix), history / f"{MODULE}_{stamp}{suffix}")
    path = promote.write(module, meta, source_code=script.read_text())
    return f"saved the new k-means to {path.relative_to(config.REPO_ROOT) if path.is_relative_to(config.REPO_ROOT) else path}"
