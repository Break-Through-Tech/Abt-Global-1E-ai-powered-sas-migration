"""Verified SAS PROC FASTCLUS / %kmeans in Python. Generated, do not edit by hand.

Promoted from migrated/program2/attempts/program2_v0.py on 2026-11-29T00:12:14Z (model google_genai:gemini-3.8-flash) by `python -m sas_agent --promote fastclus`.
Checked against every star in STAR_2025JUL.csv; provenance and the hash of the %kmeans
macro it was checked against are in fastclus.json.
"""
import numpy as np
import pandas as pd


def sas_pctldef5(sorted_values: np.ndarray, p: float) -> float:
    """
    Computes percentiles using SAS PROC UNIVARIATE default method PCTLDEF=5
    (empirical distribution function with averaging).

    Parameters:
        sorted_values: 1-D numpy array of sorted non-missing values.
        p: Percentile in the range [0, 100].

    Returns:
        The estimated percentile value.
    """
    n = len(sorted_values)
    if n == 0:
        return np.nan
    q = n * (p / 100.0)
    int_q = int(round(q))
    if abs(q - int_q) < 1e-9:
        if int_q <= 0:
            return float(sorted_values[0])
        elif int_q >= n:
            return float(sorted_values[-1])
        else:
            return float((sorted_values[int_q - 1] + sorted_values[int_q]) / 2.0)
    else:
        k = int(np.floor(q))
        k = min(max(k, 0), n - 1)
        return float(sorted_values[k])

def fastclus(values, seeds, maxiter=1000, converge=0.0, strict=None):
    """
    One PROC FASTCLUS run on 1-D values. Returns (labels, centers): a 0-based cluster
    index per value, and the final cluster centers in seed order.

    Deterministic k-means algorithm matching SAS PROC FASTCLUS:
    - Seeds are supplied explicitly (no random initialization).
    - Batch centroid updates.
    - If strict is specified (e.g. strict=1), points with distance > strict to the
      nearest cluster seed are excluded from calculating updated cluster means.
    - Post-convergence assignment assigns every observation to its nearest cluster.
    """
    vals = np.asarray(values, dtype=float)
    cents = np.asarray(seeds, dtype=float).copy()
    n_clusters = len(cents)

    for _ in range(maxiter):
        dists = np.abs(vals[:, None] - cents[None, :])
        nearest = np.argmin(dists, axis=1)
        min_dists = dists[np.arange(len(vals)), nearest]

        if strict is not None:
            mask = min_dists <= float(strict)
        else:
            mask = np.ones(len(vals), dtype=bool)

        new_cents = cents.copy()
        for k in range(n_clusters):
            k_mask = mask & (nearest == k)
            if np.any(k_mask):
                new_cents[k] = vals[k_mask].mean()

        max_change = float(np.max(np.abs(new_cents - cents)))
        cents = new_cents
        if max_change <= max(converge, 1e-12):
            break

    # Final assignment pass: assign each observation to nearest cluster center
    final_dists = np.abs(vals[:, None] - cents[None, :])
    labels = np.argmin(final_dists, axis=1)
    return labels, cents

def kmeans_stars(df, score_col="summary_score"):
    """
    The %kmeans macro for one peer group: quintile-median seeds, a first FASTCLUS pass,
    a second pass with strict=1 seeded by the first, then stars 1-5 by ascending cluster
    mean. Returns a pandas Series of stars aligned to df.index.
    """
    if df.empty:
        return pd.Series(dtype=int, index=df.index)

    series = df[score_col]
    valid_mask = series.notna()
    if not valid_mask.any():
        return pd.Series(np.nan, index=df.index, dtype=float)

    valid_scores = series[valid_mask].values.astype(float)
    sorted_scores = np.sort(valid_scores)

    # Step 1: Quintile boundaries via SAS PCTLDEF=5
    p20 = sas_pctldef5(sorted_scores, 20.0)
    p40 = sas_pctldef5(sorted_scores, 40.0)
    p60 = sas_pctldef5(sorted_scores, 60.0)
    p80 = sas_pctldef5(sorted_scores, 80.0)

    # Assign observations to quintile bins (strict SAS intervals)
    g1 = valid_scores[valid_scores <= p20]
    g2 = valid_scores[(valid_scores > p20) & (valid_scores <= p40)]
    g3 = valid_scores[(valid_scores > p40) & (valid_scores <= p60)]
    g4 = valid_scores[(valid_scores > p60) & (valid_scores <= p80)]
    g5 = valid_scores[valid_scores > p80]

    # Medians of quintiles as initial seeds
    initial_seeds = np.array([
        float(np.median(g1)) if len(g1) > 0 else np.nan,
        float(np.median(g2)) if len(g2) > 0 else np.nan,
        float(np.median(g3)) if len(g3) > 0 else np.nan,
        float(np.median(g4)) if len(g4) > 0 else np.nan,
        float(np.median(g5)) if len(g5) > 0 else np.nan,
    ], dtype=float)

    # First FASTCLUS pass
    labels1, seeds2 = fastclus(valid_scores, initial_seeds, maxiter=1000, converge=0.0, strict=None)

    # Second FASTCLUS pass with strict=1 seeded by seeds2
    labels2, final_centers = fastclus(valid_scores, seeds2, maxiter=1000, converge=0.0, strict=1.0)

    # Sort clusters by ascending summary score mean to assign stars 1 to 5
    sort_order = np.argsort(final_centers)
    cluster_to_star = {cluster_idx: star for star, cluster_idx in enumerate(sort_order, start=1)}

    assigned_stars = [cluster_to_star[lbl] for lbl in labels2]

    stars_series = pd.Series(np.nan, index=df.index, dtype=float)
    stars_series.loc[valid_mask] = assigned_stars
    return stars_series
