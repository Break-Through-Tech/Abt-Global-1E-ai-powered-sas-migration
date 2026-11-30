# Agent Workflow

How `sas_agent` migrates the CMS Star Rating SAS pack to Python: which agents run, in what order, what each one reads and writes, and how failures are fed back into a fix loop.

> Status: working draft. Sections marked **TODO** are still to be written or decided.

---

## 1. The big picture

The SAS pack is three programs that run in order and share one output library:

| Program | SAS source | Writes (library R) |
|---|---|---|
| `program0` | `0 - Data and Measure Standardization_2025Jul.sas` | `STD_DATA_2025JUL_ANALYSIS`, `MEASURE_AVERAGE_STDDEV_2025JUL`, `LESS100_MEASURE` |
| `program1` | `1 - First stage_Simple Average of Measure Scores_2025Jul.sas` | `OUTCOME_MORTALITY`, `OUTCOME_SAFETY`, `OUTCOME_READMISSION`, `PTEXP`, `PROCESS` |
| `program2` | `2 - Second Stage_Weighted Average and Categorize Star_2025Jul.sas` | `STAR_2025JUL`, `NATIONAL_AVERAGE_2025JUL` |

All three `%INCLUDE` `Star_Macros.sas`, so the macros go into every prompt.

`python -m sas_agent` runs **one LangGraph workflow per program**, in pipeline order. **IMPORTANT** Each program's final Python is passed to the next program as context (`prior_code`), and its outputs land in the shared `migrated/output/` folder, so program 1 reads what program 0 wrote, just as in SAS.

```mermaid
flowchart LR
    P0[program0 workflow] -->|code + outputs| P1[program1 workflow] -->|code + outputs| P2[program2 workflow] --> IDX[migrated/README.md<br/>status index]
```

---

## 2. One program's workflow

```mermaid
flowchart TD
    START((start)) --> analyze
    analyze --> translate --> save --> syntax_check
    syntax_check -- ok --> execute
    execute -- ok --> validate
    validate -- ok --> document
    syntax_check -- fail --> R{attempts left?}
    execute -- fail --> R
    validate -- fail --> R
    R -- yes --> fix --> save
    R -- no --> document
    document --> END((end))
```

- The **happy path** is `analyze → translate → save → syntax_check → execute → validate → document`.
- Any of the three checks can fail. The failure details go to the **fixer**, which rewrites the whole script, and the loop goes back to `save`.
- After `SAS_AGENT_MAX_FIXES` fixes (default 3), the program is documented anyway, with a `failed at <stage>` status.

Defined in `sas_agent/graph.py` (`build_graph`).

---

## 3. The runtime contract

The **runtime contract** (`sas_agent/prompts/runtime.md`) is the set of rules that every generated script must follow. It describes the environment the Python runs in, which replaces the SAS session the original programs ran in.

### 3.1 What it says

| § | Rule | In short |
|---|---|---|
| 1 | Execution | Runs standalone as `python script.py`. No user input, no SAS session. |
| 2 | Library HC (input) | Read inputs from `$SAS_INPUT_DIR` as `<lowercase dataset name>.csv`. No hardcoded paths. |
| 3 | Library R (output) | Write outputs to `$SAS_OUTPUT_DIR` as `<UPPERCASE dataset name>.csv`, `index=False`. Earlier programs' outputs are in the same folder. |
| 4 | Data types | `PROVIDER_ID` and other IDs are strings (keep leading zeros). Keep SAS's column casing. |
| 5 | Session state | No WORK datasets or macro variables from earlier programs: recompute from disk. Ignore `LIBNAME`, `%INCLUDE`, and path `%LET`s. |
| 6 | Libraries | Standard library, pandas, numpy only. No SciPy, scikit-learn, etc. |
| 6 | K-means (`{kmeans}`) | Program 2 only: import the verified module, or implement `fastclus()` / `kmeans_stars()` by hand (see section 6 of this doc). |
| 7 | Determinism | No `random` / `numpy.random`. FASTCLUS `SEED=` is a dataset of starting centers, not a random seed. |
| 8 | Required outputs (`{outputs}`) | The datasets this program must write, from `config.PROGRAMS`. |

### 3.2 Why it matters

- **It replaces the SAS session.** The SAS code depends on things Python doesn't have: `LIBNAME` paths, `%INCLUDE`, WORK datasets, macro variables. Without the contract, each translation would invent its own answer: hardcoded paths, a different file layout, or reliance on state that no longer exists.
- **It is the interface between the LLM and the deterministic checks.** The executor sets two environment variables and looks for specific files; the validator compares files by name and columns by name. A script that computes the right numbers but writes them somewhere else, or under another name, fails anyway. The contract tells the LLM exactly what the checks expect.
- **It chains the programs together.** Program 1 reads program 0's outputs from `$SAS_OUTPUT_DIR`, and program 2 reads program 1's. All three must agree on one location and one naming scheme, the way SAS library R did.
- **It prevents known failure modes ahead of time.** IDs read as numbers lose their leading zeros, so rows don't align with SAS. `sklearn.KMeans` and random starts don't reproduce PROC FASTCLUS. Lowercase columns don't match SAS's. The contract's §4, §6 and §7 rule these out before the first line is written.
- **It keeps every agent on the same page.** The translator, reviewer, fixer and documenter all get the same contract text, so the reviewer doesn't flag what the translator was told to do, and the fixer doesn't undo it.
- **It keeps runs reproducible and portable.** No hardcoded paths, no randomness, a known set of libraries: the same script gives the same result in any Codespace.

### 3.3 How it is built

The template has two placeholders, filled in for each program by `ctx()` in `graph.py` every time a prompt is built:

- `{outputs}`: the program's required datasets from `config.PROGRAMS`.
- `{kmeans}`: `kmeans.contract_section(mode)`. For program 2 this is the **reuse** text (import `kmeans_stars` from the verified module) or the **write** text (implement it, with a fixed interface). For programs 0 and 1 it is empty.

Since the contract is rebuilt on every call, it follows the run. If the verified k-means breaks during `execute`, the mode switches to `write`, and from then on the fixer gets the "implement it" contract.

### 3.4 Where it is attached in the workflow

The contract is **given** to every LLM stage as part of its prompt, and **enforced** by the code stages.

```mermaid
flowchart LR
    C[[runtime contract<br/>prompts/runtime.md]]
    C -. in prompt .-> analyze & translate & review[syntax_check:<br/>LLM review] & fix & document
    C == enforced ==> static[syntax_check:<br/>static check] & execute & validate
```

| Stage | Kind | How the contract is used |
|---|---|---|
| **analyze** | given | In `analyze.md` ("Runtime Contract (for the later translation)"), so the analysis plans around it, e.g. which inputs come from HC and which from earlier programs in R. |
| **translate** | given | In `translate.md`: the rules the script is written to. |
| **save** | — | Not used. |
| **syntax_check** | enforced + given | The static check enforces §6 and §7 in code: allowed imports, no randomness, and in k-means reuse mode, import `fastclus` and don't redefine it. The LLM review gets the full contract and checks the script against it. |
| **execute** | enforced | Provides the environment: sets `SAS_INPUT_DIR`, `SAS_OUTPUT_DIR`, and `PYTHONPATH` (so `from fastclus import …` works), runs `python <script>.py` with a time limit, deletes old outputs first, and fails if any §8 dataset wasn't written. |
| **validate** | enforced | Checks the output side: files found by dataset name, rows aligned on `PROVIDER_ID` (lost leading zeros show up as unmatched keys), columns compared by name. |
| **fix** | given | In `fix.md`, next to the failure details, so a fix doesn't break another rule while fixing the failure. |
| **document** | given | In `document.md`, so the documentation explains how to run the Python version (environment variables, file names). |

**Where the code is lenient** (only the prompt asks for it):
- Hardcoded paths: nothing detects them. A script that hardcodes a path that happens to exist would pass.
- Output file names: matched case-insensitively, so `star_2025jul.csv` is still found.
- Column casing: a casing difference is a warning in the validation report, not a failure.
- User input: nothing checks for it up front. A script that asks for input waits until the time limit.

**TODO:** decide whether any of these should be enforced (e.g. a static check for path literals).

---

## 4. The agents

| Node | Kind | Model | Reads | Writes | Blocks? |
|---|---|---|---|---|---|
| **analyze** | LLM | main (full thinking) | SAS source, macros, runtime contract, earlier programs' Python | `analysis.md` | — |
| **translate** | LLM | main | analysis + the same context | the script (in state) | — |
| **save** | code | — | script | `<program>.py`, `attempts/<program>_vN.py` | — |
| **syntax_check** | code + LLM | light | script, SAS source | `syntax_review.md` | static check: yes · LLM review: advisory |
| **execute** | code | — | script | `execution.log`, outputs in `migrated/output/` | yes |
| **validate** | code | — | outputs, `SAS Output CSV/` | `validation_report.md` (+ `kmeans_check.md`) | yes |
| **fix** | LLM | main | failure details, review, analysis, current script, SAS source | `attempts/fix_report_N.md`, new script | — |
| **document** | LLM | light | final script, analysis, validation result | `documentation.md` | — |

"Main" is `SAS_AGENT_MODEL` (default `gemini-3.8-flash`) at its default thinking; "light" is the same model with `SAS_AGENT_LIGHT_THINKING` (default `low`).

### 4.1 Migrator: analyze + translate
Prompts: `prompts/analyze.md`, `prompts/translate.md`, both on top of `prompts/system.md`.

The analysis is written first (business purpose, datasets, step-by-step logic, SAS semantics to watch) and saved right away, so it survives a later failure. Translation then turns it into one standalone script that follows the **runtime contract** (section 3): read inputs from `SAS_INPUT_DIR`, write outputs to `SAS_OUTPUT_DIR`, use the SAS dataset names, pandas/numpy only.

**TODO:** describe what the analysis is expected to cover and how good it has been in practice.

### 4.2 Syntax & semantics checker
Module: `syntax_checker.py`, prompt `prompts/syntax_check.md`.

1. **Static check (blocking).** Does the script parse? Does it import only the standard library, pandas, and numpy? No `random` or `numpy.random` at all, so runs are deterministic. In k-means reuse mode it must import `fastclus` and must not redefine it.
2. **LLM review (advisory).** A line-by-line review against the SAS source. It can raise false alarms, so it never blocks; it is saved and handed to the fixer as context. Skip it with `SAS_AGENT_LLM_REVIEW=0`.

### 4.3 Executor
Module: `executor.py`.

Runs the script as a subprocess with `SAS_INPUT_DIR` / `SAS_OUTPUT_DIR` set and a time limit (`SAS_AGENT_EXEC_TIMEOUT`). It fails if the script exits non-zero, times out, or doesn't write every required output. The failure summary includes the tail of stderr.

> The executor runs LLM-generated code. Run it in the Codespace or a container.

### 4.4 Validator
Module: `validator.py`. Deterministic, no LLM.

For each output dataset, compares the Python CSV with SAS's CSV export:
- file exists and is readable
- row count
- columns: missing, extra, casing
- rows aligned on a key (`PROVIDER_ID`, `_STAT_`, `measure_name`), so row order doesn't matter
- every cell: numbers within `rtol=1e-6` / `atol=1e-9`, at the precision SAS exported the column with; other values exactly

The report gives an overall **agreement %** (share of SAS cells reproduced) and examples of each mismatch. Re-run it any time without the LLM: `python -m sas_agent --validate-only`.

### 4.5 Fixer
Prompt: `prompts/fix.md`.

Gets the failed stage, attempt number, the failure details (static problems, execution summary, or validation report), the advisory review, the analysis, the current script, and the SAS source. It explains the root cause, changes only what's needed, and returns the full script. Its reasoning is kept in `attempts/fix_report_N.md`, and every script version in `attempts/`, so you can diff what each fix changed.

### 4.6 Documenter
Module: `documenter.py`, prompt `prompts/document.md`.

Writes wiki-style `documentation.md` per program for maintainers who may not know SAS: overview, inputs/outputs, processing steps with formulas, SAS-to-Python mapping, and the validation status. After all programs run, it writes `migrated/README.md`, a deterministic status table.

### 4.7 How the LLM is called: streaming, timeouts, retries
Module: `llm.py` (`ask`). Every LLM stage goes through it.

A Gemini call with full thinking can take several minutes. Before, `ask` waited for the full answer: the console showed nothing for minutes, and a call that was still working looked exactly like one that had stalled. Now:

- **The reply is streamed** (`llm.stream`), Gemini's thinking included (`include_thoughts=True`). The answer arrives in chunks as it is generated, instead of in one piece at the end.
- **A progress line every 15 seconds** says whether Gemini is still thinking or already writing, and how much it has written (example numbers):
  ```
      [llm]   45s thinking (38 chunks)
      [llm]  120s writing (14,302 chars)
      [llm] done in 161s: 52110 in, 18877 out (9120 of them thinking)
  ```
- **A time limit and fewer retries.** One call may take `SAS_AGENT_LLM_TIMEOUT` seconds (default 600) and is retried `SAS_AGENT_LLM_RETRIES` times (default 1). The client's default of 6 retries once let a single stalled call wait for over an hour with no output.
- **Bad replies fail loudly.** A blocked reply (safety, recitation) or one cut off at the token limit raises an error instead of handing half a script to the next step.

Streaming doesn't make Gemini generate faster: a call takes about as long as before. What it saves is *our* time. We can see at once that a call is progressing, spot a stall in seconds instead of after minutes of silence, and the timeout ends a stalled call instead of letting the run hang. Each step's CLI line also carries a timestamp and the step's duration, so you can see where the time goes.

---

## 5. Shared state

Each workflow carries a `MigrationState` (`graph.py`):

| Field | Meaning |
|---|---|
| `program_id`, `prior_code` | which program; Python of earlier programs |
| `analysis`, `code` | migrator output; current script |
| `attempts` | fixes applied so far |
| `failed_stage`, `failure` | `syntax` / `execution` / `validation` / `None`, and its details for the fixer |
| `review`, `validation`, `agreement` | latest LLM review, validation report, agreement % |
| `kmeans_mode`, `kmeans_note` | `reuse` / `write` for program 2 (below) |
| `status` | final: `validated` or `failed at <stage>` |

The LLM itself is not in the state: nodes close over it in `build_graph`, which lets the tests pass in a fake model.

---

## 6. Special case: k-means (PROC FASTCLUS) in program 2

Program 2 assigns stars with `%kmeans`, which is **the hardest part to reproduce exactly**. So the pipeline can **reuse** a k-means that already matched SAS, instead of asking Gemini to write it again every run.

### 6.1 Why we save it

Every run regenerates every script. Program 2's script, its `attempts/` versions, and its reports in `migrated/` are overwritten by the next run, and `migrated/` isn't committed. So once Gemini wrote a k-means that reproduced every SAS star, **the next run threw it away**, and nothing guaranteed that the next k-means would be as good:

- Gemini doesn't write the same code twice. A run that got the clustering right could be followed by one that didn't, and we'd have no copy of the version that worked.
- Even inside one run, a fix can make the k-means worse. In the first run that matched, the fixer later added a fallback for empty quintile bins that SAS doesn't have. The version saved was the one from **before** that fix (`program2_v0.py`).
- With no copy of known-good code, a failure in program 2 was hard to locate: was the clustering wrong, or something around it?

So we decided to **keep the first k-means that passed every test**: it reproduced all 2,891 SAS stars in `STAR_2025JUL.csv`, checked against SAS's own summary scores, peer group by peer group. It's saved in `sas_agent/verified/fastclus.py`, which is committed. `verified/fastclus.json` records where it came from: the script, the model, the commit, and a hash of the `%kmeans` macro it was checked against.

**Gemini can still write its own k-means.** The saved module is used only while it's still valid, and the pipeline goes back to writing one when it isn't:
- the `%kmeans` macro in `Star_Macros.sas` changed (whitespace doesn't count), or the saved files are missing or broken;
- the saved module no longer reproduces every SAS star;
- the saved module fails inside the generated script (import error, or an exception in `fastclus.py`).

A k-means that Gemini writes replaces the saved one only if it also matches every SAS star **and** program 2 validates. The previous version moves to `verified/history/`, so a known-good version is never lost. Review that change in git and commit it.

### 6.2 How it works

```mermaid
flowchart TD
    A[analyze program2] --> C{verified/fastclus.py<br/>exists, %kmeans macro hash unchanged,<br/>still matches every SAS star?}
    C -- yes --> REUSE[reuse mode:<br/>script imports kmeans_stars]
    C -- no --> WRITE[write mode:<br/>Gemini writes fastclus + kmeans_stars]
    REUSE -- module breaks at runtime --> WRITE
    WRITE --> V{program validates and<br/>k-means matches all 2,891 stars?}
    V -- yes --> SAVE[save as new verified/fastclus.py<br/>old one to verified/history/]
    V -- no --> FIX[fixer also gets kmeans_check.md<br/>per-peer-group comparison]
```

- Modules: `kmeans.py` (choose mode, contract text, save), `fastclus_check.py` (checks a k-means against `STAR_2025JUL.csv` alone, no LLM), `promote.py` (`--promote fastclus` by hand).
- `verified/fastclus.json` records where the module came from and the macro hash it was checked against.
- The console prints a `k-means: …` line saying which mode ran and why.

---

## 7. What a run leaves behind

```
migrated/
├── README.md                  status table for every program
├── output/                    the Python outputs (library R)
└── <program>/
    ├── <program>.py           final script
    ├── analysis.md
    ├── syntax_review.md
    ├── execution.log
    ├── validation_report.md
    ├── kmeans_check.md        program 2, write mode only
    ├── documentation.md
    └── attempts/              every script version + fix reports
```

---

## 8. Open questions / next steps

**TODO:** to discuss and fill in together. Some candidates:
- Should the LLM review ever block (e.g. high-severity findings only)?
- Is 3 fix attempts the right budget? Track how many fixes each program needs per run.
- Should the "reuse a verified component" pattern extend beyond k-means (e.g. macros like `%keep_hos`)?
- How do we evaluate documentation quality, beyond "it was written"?
- Results so far: agreement % and fix counts per program.
