"""Tests a k-means (PROC FASTCLUS / %kmeans) implementation against SAS's own star ratings.

STAR_2025JUL.csv holds both the input SAS clustered (`summary_score`, per peer group
`cnt_grp`) and its result (`star`), so the clustering can be checked on its own, without
running the rest of program 2 and without an LLM.

The runtime contract asks the generated program 2 for two top-level functions:

    fastclus(values, seeds, maxiter=1000, converge=0.0, strict=None) -> (labels, centers)
    kmeans_stars(df, score_col="summary_score") -> pd.Series   # the %kmeans macro

`extract_kmeans()` pulls them (with the script's imports and other top-level functions)
out of a script without running the script itself, and `check_kmeans_stars()` compares
the stars it gives with SAS for every peer group.
"""

import ast
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import pandas as pd

from . import config

STAR_FILE = "STAR_2025JUL.csv"
REQUIRED_FUNCTIONS = ("fastclus", "kmeans_stars")


def load_star_cases() -> dict[str, pd.DataFrame]:
    """SAS's input and output per peer group: {cnt_grp: df[PROVIDER_ID, summary_score, star]}.

    Hospitals without a peer group (report_indicator=0) get no star and are left out.
    """
    df = pd.read_csv(config.SAS_EXPECTED_DIR / STAR_FILE, dtype={"PROVIDER_ID": str})
    df = df[df["cnt_grp"].notna()]
    return {
        str(grp).strip(): sub[["PROVIDER_ID", "summary_score", "star"]].reset_index(drop=True)
        for grp, sub in df.groupby("cnt_grp")
    }


def extract_kmeans(code: str, filename: str = "<generated>") -> dict[str, Callable]:
    """Return {name: function} for fastclus and kmeans_stars defined in `code`.

    Only the script's imports and top-level `def`s are executed, never its main body, so
    this reads no data and writes no files. Raises ValueError if a function is missing.
    """
    tree = ast.parse(code, filename=filename)
    kept = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom, ast.FunctionDef))]
    defined = {n.name for n in kept if isinstance(n, ast.FunctionDef)}
    missing = [name for name in REQUIRED_FUNCTIONS if name not in defined]
    if missing:
        raise ValueError(
            f"{filename} does not define top-level {', '.join(missing)}() as the runtime contract requires"
        )
    namespace: dict = {"__name__": "kmeans_under_test"}
    exec(compile(ast.Module(body=kept, type_ignores=[]), filename, "exec"), namespace)
    return {name: namespace[name] for name in REQUIRED_FUNCTIONS}


@dataclass
class GroupResult:
    group: str
    hospitals: int
    mismatches: int
    error: str | None = None
    examples: list[str] = field(default_factory=list)  # a few "PROVIDER_ID: python X, SAS Y"


@dataclass
class KmeansReport:
    groups: list[GroupResult]

    @property
    def passed(self) -> bool:
        return all(g.error is None and g.mismatches == 0 for g in self.groups)

    @property
    def mismatches(self) -> int:
        return sum(g.mismatches for g in self.groups)

    def summary(self) -> str:
        total = sum(g.hospitals for g in self.groups)
        head = "PASSED" if self.passed else "FAILED"
        lines = [f"k-means check {head}: {total - self.mismatches:,} of {total:,} stars match SAS ({STAR_FILE})."]
        for g in self.groups:
            if g.error:
                lines.append(f"- {g.group}: error: {g.error}")
            else:
                lines.append(f"- {g.group}: {g.mismatches} of {g.hospitals} differ")
                lines += [f"    {e}" for e in g.examples]
        return "\n".join(lines)


def check_kmeans_stars(kmeans_stars: Callable, max_examples: int = 5) -> KmeansReport:
    """Run `kmeans_stars` on each peer group's SAS summary scores and compare with SAS's stars."""
    results = []
    for group, case in load_star_cases().items():
        try:
            stars = kmeans_stars(case[["PROVIDER_ID", "summary_score"]].copy(), "summary_score")
            stars = pd.Series(stars).reset_index(drop=True).astype(float)
            if len(stars) != len(case):
                raise ValueError(f"returned {len(stars)} stars for {len(case)} hospitals")
        except Exception as e:  # noqa: BLE001 - any failure of generated code is a result
            results.append(GroupResult(group, len(case), len(case), error=f"{type(e).__name__}: {e}"))
            continue
        differ = stars.ne(case["star"].astype(float))
        examples = [
            f"{case.at[i, 'PROVIDER_ID']} (score {case.at[i, 'summary_score']:.6f}): python {stars[i]:g}, SAS {case.at[i, 'star']:g}"
            for i in differ[differ].index[:max_examples]
        ]
        results.append(GroupResult(group, len(case), int(differ.sum()), examples=examples))
    return KmeansReport(results)


def check_script(path: Path) -> KmeansReport:
    """Extract the k-means from a generated script and check it against SAS."""
    funcs = extract_kmeans(path.read_text(), path.name)
    return check_kmeans_stars(funcs["kmeans_stars"])
