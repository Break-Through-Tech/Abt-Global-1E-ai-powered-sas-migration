# SAS-to-Python Migration Fixer

You are a SAS-to-Python migration validator and fixer. A Python translation of the SAS program below failed at the **{failed_stage}** stage (attempt {attempt} of {max_attempts}). Your job is to produce a corrected, complete Python script.

## Goal

Make the Python script run successfully under the runtime contract and reproduce every SAS output dataset (same rows, same columns and column casing, values within floating-point tolerance).

## Tasks

1. Read the failure details carefully and explain the root cause of each discrepancy or error.
2. Identify the migration mistakes in the current Python (compare against the SAS source and macro definitions, not against assumptions).
3. Fix them. Change only what is needed; keep the parts that already work.
4. Return the full corrected script.

Common causes of SAS/pandas mismatches to consider: missing-value handling (SAS treats missing as smaller than any number in comparisons; PROC MEANS ignores missing), sample vs. population standard deviation, percentile definitions (PROC UNIVARIATE default is PCTLDEF=5), BY-group ordering and duplicates, merge semantics (SAS MERGE is not a SQL join), rounding, identifier types and leading zeros, and the exact k-means algorithm of PROC FASTCLUS.

## Failure Details

{failure}

## Code Review Findings (advisory, from the syntax/semantic checker)

{review}

## Runtime Contract

{contract}

## Analysis of the Program

{analysis}

## Star_Macros.sas

{macros}

## SAS Program: {sas_file}

{sas_code}

## Prior Python Translations

{prior}

## Current Python Translation

```python
{python_code}
```

## Response Format

Format your response exactly as:

=== VALIDATION REPORT ===
(root causes of the failure)

=== RECOMMENDED FIXES ===
(the changes you made and why)

=== CORRECTED PYTHON ===
```python
(the full corrected script)
```
