"""The k-means (PROC FASTCLUS / %kmeans) check against SAS's STAR_2025JUL stars.

REFERENCE below is a small, known-good %kmeans used only to prove the checker itself
works: it must pass, and versions with one SAS detail wrong must fail. The k-means in the
pipeline is the one Gemini writes into migrated/program2/program2.py, checked by the
last test whenever that file exists.
"""

import pytest

from sas_agent import config
from sas_agent.fastclus_check import check_kmeans_stars, check_script, extract_kmeans

REFERENCE = '''
import numpy as np
import pandas as pd


def fastclus(values, seeds, maxiter=1000, converge=0.0, strict=None):
    x = np.asarray(values, dtype=float)
    centers = np.asarray(seeds, dtype=float)
    for _ in range(maxiter):
        dist = np.abs(x[:, None] - centers[None, :])
        labels = dist.argmin(axis=1)
        used = dist.min(axis=1) <= strict if strict is not None else np.ones(len(x), bool)
        new = np.array([
            x[(labels == k) & used].mean() if ((labels == k) & used).any() else centers[k]
            for k in range(len(centers))
        ])
        if np.max(np.abs(new - centers)) <= converge:
            centers = new
            break
        centers = new
    return labels, centers


def kmeans_stars(df, score_col="summary_score"):
    x = df[score_col].to_numpy(dtype=float)
    cuts = np.percentile(x, [20, 40, 60, 80], method="inverted_cdf")
    quintile = np.digitize(x, cuts, right=True)
    seeds = [np.median(x[quintile == k]) for k in range(5)]
    _, first = fastclus(x, seeds)
    labels, centers = fastclus(x, first, strict=1)
    rank = np.argsort(np.argsort(centers)) + 1
    return pd.Series(rank[labels], index=df.index)
'''


def _stars(code: str):
    return extract_kmeans(code)["kmeans_stars"]


def test_reference_kmeans_reproduces_every_sas_star():
    report = check_kmeans_stars(_stars(REFERENCE))
    assert report.passed, report.summary()
    assert sum(g.hospitals for g in report.groups) == 2891  # hospitals with a star
    assert len(report.groups) == 3


@pytest.mark.parametrize(
    "wrong, replacement",
    [
        ("strict=1)", "strict=None)"),  # second pass without strict=1
        ("_, first = fastclus(x, seeds)", "first = seeds"),  # skip the first pass
        ("for _ in range(maxiter):", "for _ in range(1):"),  # stop before convergence
    ],
)
def test_check_catches_kmeans_mistakes(wrong, replacement):
    assert wrong in REFERENCE
    report = check_kmeans_stars(_stars(REFERENCE.replace(wrong, replacement)))
    assert not report.passed
    assert "FAILED" in report.summary()


def test_extract_runs_only_definitions_and_reports_missing_functions():
    # The script body (which would read data / exit) is not run.
    code = REFERENCE + "\nraise SystemExit('main body ran')\n"
    funcs = extract_kmeans(code)
    assert set(funcs) == {"fastclus", "kmeans_stars"}

    with pytest.raises(ValueError, match="kmeans_stars"):
        extract_kmeans("import numpy as np\n\ndef fastclus(values, seeds):\n    pass\n")


def test_errors_in_generated_kmeans_are_reported_not_raised():
    report = check_kmeans_stars(lambda df, col: 1 / 0)
    assert not report.passed
    assert "ZeroDivisionError" in report.summary()


def test_generated_program2_kmeans_matches_sas():
    script = config.MIGRATED_DIR / "program2" / "program2.py"
    if not script.exists():
        pytest.skip("program 2 has not been migrated yet")
    if "from fastclus import" in script.read_text():
        pytest.skip("program 2 imports the verified k-means (checked by test_promote)")
    report = check_script(script)
    assert report.passed, report.summary()
