# Runtime Contract

## 1. Execution Requirements

- The generated Python script must run as a standalone script using `python script.py`.
- Do not prompt the user for input.
- Do not depend on an active SAS session.

## 2. SAS Library: HC (Input)

- HC represents the input data library in the original SAS program.
- Read input datasets from a configurable directory provided through the `SAS_INPUT_DIR` environment variable.
- Assume input datasets are available as CSV files.
- Use the original SAS dataset names as filenames, converted to lowercase, with the `.csv` extension.
- Do not hardcode file paths.

## 3. SAS Library: R (Output)

- R represents the output data library in the original SAS program.
- Write output datasets to a configurable directory provided through the `SAS_OUTPUT_DIR` environment variable.
- Output filenames must use uppercase dataset names with the `.csv` extension.
- Export CSV files using `index=False`.
- Datasets written to R by earlier programs are available in the same output directory, following the same naming convention.

## 4. Data Types

- Read `PROVIDER_ID` and any other identifier columns as strings.
- Preserve leading zeros in identifiers.
- Preserve the column casing used in the SAS output.

## 5. SAS Session and Dependencies

- SAS session state from earlier programs, including WORK datasets and macro variables, is not available.
- Recompute anything needed from datasets stored on disk.
- Ignore `LIBNAME`, `%INCLUDE`, and path-related `%LET` statements. The runtime contract replaces these configurations.

## 6. Allowed Libraries

Use only:
- Python standard library
- pandas
- numpy

Do not use SciPy, scikit-learn, or other third-party libraries. In particular, implement
SAS PROC FASTCLUS k-means by hand (seeds, `strict=` handling, and convergence as SAS does),
because library k-means implementations do not reproduce its results.

If the program uses PROC FASTCLUS (the `%kmeans` macro), put the clustering in exactly these
two top-level functions, with these names and parameters:

```python
def fastclus(values, seeds, maxiter=1000, converge=0.0, strict=None):
    """One PROC FASTCLUS run on 1-D values. Returns (labels, centers): a 0-based cluster
    index per value, and the final cluster centers in seed order."""

def kmeans_stars(df, score_col="summary_score"):
    """The %kmeans macro for one peer group: quintile-median seeds, a first FASTCLUS pass,
    a second pass with strict=1 seeded by the first, then stars 1-5 by ascending cluster
    mean. Returns a pandas Series of stars aligned to df.index."""
```

- Call `kmeans_stars` once per peer group (`cnt_grp`), as the SAS program calls `%kmeans`.
- Both functions must be self-contained: they may use imports and other top-level
  functions, but not module-level variables, data read by the script, or environment
  variables. They are tested on their own against SAS's star ratings.

Implement data transformations and calculations using pandas wherever possible.

## 7. Determinism (no randomness)

The pipeline is fully deterministic, and the Python must be too.

- In PROC FASTCLUS, `SEED=<dataset>` is **not** a random-number seed. It names a dataset of
  **initial cluster centers**: first the medians of the summary-score quintiles, then the
  centers from the first FASTCLUS pass. Use exactly those values as the starting centers.
- Do not use random initialization, sampling, or shuffling anywhere. Do not import `random`
  or use `numpy.random` (including `np.random.seed`, `default_rng`, or `RandomState`).
  Scripts that do so are rejected before they run.

## 8. Required Output Datasets

The program must produce the following datasets:

{outputs}

## 9. Final Execution Requirement

Generate a standalone Python script that follows the input/output conventions and library restrictions described above.