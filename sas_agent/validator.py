"""Validator: compares the Python outputs of a program with the SAS outputs (ground truth).

Originally a standalone script (PR #14) that compared one CSV and asked Gemini for fixes.
Now the comparison is deterministic and covers every output dataset of a program; the
"recommend fixes / corrected Python" half lives in the fixer node (prompts/fix.md), which
receives this report whenever validation fails.

Checks per dataset:
- the file exists and can be read
- row count
- columns: missing, extra, and casing differences
- rows aligned on a key column (PROVIDER_ID, _STAT_, ...) so row order doesn't matter;
  keys present on only one side are reported (e.g. lost leading zeros in PROVIDER_ID)
- every cell: numeric columns within rtol/atol (missing == missing), other columns exactly.
  When SAS exported a column with a fixed number of decimals (e.g. PROC MEANS' Mean as
  -0.073484), a Python value that rounds to the SAS value also matches: the CSV holds no
  more precision than that to compare against. Such columns are listed in the report.
"""

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from . import config
from .executor import output_path

_MISSING = ["", "."]  # how SAS and pandas write missing values to CSV


@dataclass
class ColumnMismatch:
    column: str
    count: int
    max_abs_diff: float | None
    examples: list[tuple[str, str, str]]  # (row key, SAS value, Python value)


@dataclass
class DatasetResult:
    name: str
    error: str | None = None
    rows_expected: int = 0
    rows_actual: int = 0
    key: str | None = None
    missing_columns: list[str] = field(default_factory=list)
    extra_columns: list[str] = field(default_factory=list)
    case_differences: list[tuple[str, str]] = field(default_factory=list)  # (SAS, Python)
    only_in_sas: list[str] = field(default_factory=list)
    only_in_python: list[str] = field(default_factory=list)
    mismatches: list[ColumnMismatch] = field(default_factory=list)
    # (SAS column, decimals) matched only after rounding Python to SAS's exported decimals
    rounded_columns: list[tuple[str, int]] = field(default_factory=list)
    cells_total: int = 0
    cells_matched: int = 0

    @property
    def passed(self) -> bool:
        return (
            self.error is None
            and self.rows_expected == self.rows_actual
            and not self.missing_columns
            and not self.only_in_sas
            and not self.only_in_python
            and not self.mismatches
        )

    @property
    def agreement(self) -> float:
        if self.error is not None:
            return 0.0
        return 100.0 if self.cells_total == 0 else 100.0 * self.cells_matched / self.cells_total


@dataclass
class ValidationReport:
    program_id: str
    datasets: list[DatasetResult]

    @property
    def passed(self) -> bool:
        return all(d.passed for d in self.datasets)

    @property
    def agreement(self) -> float:
        """Share of expected SAS cells reproduced, across all datasets of the program."""
        total = sum(max(d.cells_total, 1) if d.error else d.cells_total for d in self.datasets)
        matched = sum(d.cells_matched for d in self.datasets if d.error is None)
        return 100.0 if total == 0 else 100.0 * matched / total

    def to_markdown(self, max_columns: int = 15) -> str:
        status = "PASS" if self.passed else "FAIL"
        lines = [
            f"# Validation report: {self.program_id}",
            "",
            f"**Status: {status}** -- overall cell agreement {self.agreement:.4f}% "
            f"(numeric tolerance rtol={config.RTOL:g}, atol={config.ATOL:g})",
            "",
            "| Dataset | Status | SAS rows | Python rows | Missing cols | Extra cols | Mismatched cols | Agreement |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for d in self.datasets:
            lines.append(
                f"| {d.name} | {'PASS' if d.passed else 'FAIL'} | {d.rows_expected} | {d.rows_actual} | "
                f"{len(d.missing_columns)} | {len(d.extra_columns)} | {len(d.mismatches)} | {d.agreement:.4f}% |"
            )
        for d in self.datasets:
            if d.passed and not d.case_differences and not d.extra_columns and not d.rounded_columns:
                continue
            lines += ["", f"## {d.name}"]
            if d.error:
                lines.append(f"- **Error:** {d.error}")
                continue
            if d.rows_expected != d.rows_actual:
                lines.append(f"- Row count differs: SAS {d.rows_expected}, Python {d.rows_actual}.")
            if d.missing_columns:
                lines.append(f"- Columns missing from Python output: {', '.join(d.missing_columns)}")
            if d.extra_columns:
                lines.append(f"- Extra columns in Python output (warning): {', '.join(d.extra_columns)}")
            if d.case_differences:
                diffs = ", ".join(f"{s} -> {p}" for s, p in d.case_differences)
                lines.append(f"- Column name casing differs (warning): {diffs}")
            if d.rounded_columns:
                cols = ", ".join(f"{c} ({n} decimals)" for c, n in d.rounded_columns)
                lines.append(f"- Compared at the precision SAS exported (note): {cols}")
            if d.only_in_sas:
                lines.append(
                    f"- {len(d.only_in_sas)} {d.key} values in SAS but not Python, e.g. {d.only_in_sas[:5]}"
                )
            if d.only_in_python:
                lines.append(
                    f"- {len(d.only_in_python)} {d.key} values in Python but not SAS, e.g. {d.only_in_python[:5]}"
                )
            if d.mismatches:
                lines += ["", "| Column | Mismatched rows | Max abs diff | Examples (key: SAS vs Python) |", "|---|---|---|---|"]
                for m in sorted(d.mismatches, key=lambda m: -m.count)[:max_columns]:
                    diff = "" if m.max_abs_diff is None else f"{m.max_abs_diff:.6g}"
                    ex = "; ".join(f"{k}: {s!r} vs {p!r}" for k, s, p in m.examples)
                    lines.append(f"| {m.column} | {m.count} | {diff} | {ex} |")
                if len(d.mismatches) > max_columns:
                    lines.append(f"| ... {len(d.mismatches) - max_columns} more columns | | | |")
        return "\n".join(lines) + "\n"


def _read(path: Path) -> pd.DataFrame:
    try:
        df = pd.read_csv(path, dtype=str, keep_default_na=False)
    except pd.errors.EmptyDataError:
        return pd.DataFrame()
    return df.apply(lambda s: s.str.strip())


def _as_numeric(s: pd.Series) -> pd.Series | None:
    """Numeric version of a string column, or None if it isn't a numeric column."""
    present = ~s.isin(_MISSING)
    nums = pd.to_numeric(s.where(present), errors="coerce")
    if nums[present].isna().any():
        return None
    return nums


def _exported_decimals(s: pd.Series) -> int | None:
    """Decimals SAS wrote for a numeric column: the most found in any value.

    None when no value has a decimal point (integer columns stay exact) or a value is in
    exponent notation. Taking the column maximum keeps a short value such as 0.5 in a
    full-precision column from loosening its comparison.
    """
    present = s[~s.isin(_MISSING)]
    if present.empty or present.str.contains(r"[eE]").any() or not present.str.contains(r"\.").any():
        return None
    return int(present.str.extract(r"\.(\d*)$")[0].fillna("").str.len().max())


def compare_dataset(name: str, expected_path: Path, actual_path: Path | None) -> DatasetResult:
    result = DatasetResult(name)
    if actual_path is None:
        result.error = f"Python did not write {name}.csv"
        return result
    try:
        exp, act = _read(expected_path), _read(actual_path)
    except Exception as e:  # unreadable output is a validation failure, not a crash
        result.error = f"Could not read output: {e}"
        return result

    result.rows_expected, result.rows_actual = len(exp), len(act)

    # Match columns case-insensitively; report casing differences separately.
    act_by_lower = {c.lower(): c for c in act.columns}
    exp_by_lower = {c.lower(): c for c in exp.columns}
    common = []  # (sas column, python column)
    for c in exp.columns:
        if c.lower() in act_by_lower:
            common.append((c, act_by_lower[c.lower()]))
            if act_by_lower[c.lower()] != c:
                result.case_differences.append((c, act_by_lower[c.lower()]))
        else:
            result.missing_columns.append(c)
    result.extra_columns = [c for c in act.columns if c.lower() not in exp_by_lower]
    result.cells_total = len(exp) * len(exp.columns)

    # Align rows on a key (with an occurrence counter so duplicate keys still line up).
    key = next(
        ((s, p) for s, p in common if s.lower() in {k.lower() for k in config.KEY_COLUMNS}),
        None,
    )
    if key is not None:
        result.key = key[0]
        e = exp.assign(_k=exp[key[0]], _n=exp.groupby(key[0]).cumcount())
        a = act.assign(_k=act[key[1]], _n=act.groupby(key[1]).cumcount())
        merged = e.merge(a, on=["_k", "_n"], how="outer", suffixes=("__sas", "__py"), indicator=True)
        result.only_in_sas = merged.loc[merged["_merge"] == "left_only", "_k"].tolist()
        result.only_in_python = merged.loc[merged["_merge"] == "right_only", "_k"].tolist()
        both = merged[merged["_merge"] == "both"]
        labels = both["_k"].astype(str).tolist()

        def pair(s_col, p_col):
            # merge() only adds suffixes when both sides share a column name.
            s = both[f"{s_col}__sas"] if f"{s_col}__sas" in both else both[s_col]
            p = both[f"{p_col}__py"] if f"{p_col}__py" in both else both[p_col]
            return s.reset_index(drop=True), p.reset_index(drop=True)
    else:
        n = min(len(exp), len(act))
        labels = [f"row {i + 1}" for i in range(n)]

        def pair(s_col, p_col):
            return exp[s_col].iloc[:n].reset_index(drop=True), act[p_col].iloc[:n].reset_index(drop=True)

    for s_col, p_col in common:
        s, p = pair(s_col, p_col)
        s_num = _as_numeric(s)
        p_num = _as_numeric(p) if s_num is not None else None
        max_diff = None
        if s_num is not None and p_num is not None:
            both_missing = s_num.isna() & p_num.isna()
            close = pd.Series(np.isclose(s_num, p_num, rtol=config.RTOL, atol=config.ATOL, equal_nan=False))
            decimals = _exported_decimals(s)
            if decimals is not None:
                # Within half a unit of SAS's last exported decimal (plus float noise).
                half_unit = 0.5 * 10.0**-decimals
                rounded = (s_num - p_num).abs() <= half_unit * (1 + 1e-9)
                if (rounded & ~close).any():
                    result.rounded_columns.append((s_col, decimals))
                close = close | rounded
            match = both_missing | close
            diffs = (s_num - p_num).abs()[~match]
            if diffs.notna().any():
                max_diff = float(diffs.max())
        else:
            s_missing, p_missing = s.isin(_MISSING), p.isin(_MISSING)
            match = (s == p) | (s_missing & p_missing)
        result.cells_matched += int(match.sum())
        if not match.all():
            bad = [i for i, ok in enumerate(match) if not ok]
            examples = [(labels[i], s.iloc[i], p.iloc[i]) for i in bad[:3]]
            result.mismatches.append(ColumnMismatch(s_col, len(bad), max_diff, examples))
    return result


def validate_program(program_id: str) -> ValidationReport:
    program = config.get_program(program_id)
    return ValidationReport(
        program_id,
        [
            compare_dataset(d, config.SAS_EXPECTED_DIR / f"{d}.csv", output_path(d))
            for d in program.outputs
        ],
    )
