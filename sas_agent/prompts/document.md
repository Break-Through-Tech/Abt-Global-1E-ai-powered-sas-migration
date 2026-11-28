# Migration Documentation

Write wiki-style documentation (Markdown) for one program of the migrated pipeline. The readers are analysts and engineers who will maintain the Python version and who may not know SAS. The goal is to preserve the business knowledge embedded in the legacy SAS code.

Use these sections:

## 1. Overview
What the program does in the CMS Overall Hospital Quality Star Rating methodology, and where it sits in the pipeline (what it consumes from earlier programs, what later programs use from it).

## 2. Inputs and Outputs
A table of every input and output dataset: name, source/destination, grain (one row per what), and key columns.

## 3. Processing Steps
The methodology step by step, in execution order. For each step: what it does and why (in business terms), the SAS construct it came from, and the Python function that now implements it. Include formulas where calculations are involved (e.g. standardization, weighting, group scores, clustering).

## 4. SAS-to-Python Notes
SAS behaviors that needed special handling in Python (missing values, statistics definitions, k-means, merges, rounding, etc.) and how the Python handles them.

## 5. Validation Status
Summarize the validation results below: whether the Python output matches SAS, and any remaining discrepancies with their likely cause. Do not overstate: if validation did not pass, say so clearly.

## 6. How to Run
How to run the Python script (environment variables, input and output locations).

Base the documentation only on the material below. Do not invent behavior.

---

## Analysis of the SAS Program

{analysis}

## SAS Program: {sas_file}

{sas_code}

## Final Python Translation

```python
{python_code}
```

## Validation Results

{validation}

## Runtime Contract

{contract}
