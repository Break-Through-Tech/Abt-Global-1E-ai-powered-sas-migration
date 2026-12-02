# Abt Global - AI-Powered SAS Migration

---

### 👥 **Team Members**

| Name             | GitHub Handle | Contribution                                                             |
|------------------|---------------|--------------------------------------------------------------------------|
|  Sameer Desale   | @dsamee | Challenge Advisor            |
|  Aram Ramos  | @aramseries  | AI Coach  |
|   Emma Jee   | @emmners |   Team Member  |
|  Sudeshna Deb  | @sudeshnadeb11 | Team Member  |
| Aster Cheung | @Aster-Cheung | Team Member |
|Sinmiloluwa Akande | @sinmiloluwa-mbj | Team Member  |
|Agrima Jain | @agrimajn | Team Member  |
| Juan Contreras | @xJU4Nx | Team Member |
|God'iss Stone | @glstone-glitch | Team Member |
|Moukthika Nellutla| @Mnellutla1120 | Team Member |
---

## 🎯 **Project Highlights**

- Developed an Agentic AI system that automates the migration of legacy SAS workflows to Python through code translation, validation, and documentation.
- Built an end-to-end framework that translates SAS programs, compares SAS and Python outputs, and identifies discrepancies to improve migration accuracy.
- Generated automated documentation of SAS data processing logic, helping preserve business knowledge and accelerate modernization efforts.

---

## 🏗️ Project Overview

This project was proposed as part of the Breakthrough Tech AI Program to explore how Agentic AI and Large Language Models (LLMs) can be used to modernize legacy analytics workflows.

The objective is to build a system that automates the migration of SAS data processing pipelines to Python. The solution will translate SAS programs into Python, validate that the translated code produces equivalent results, identify discrepancies, and generate documentation describing the underlying data processing logic. The project will be evaluated using a real-world SAS pipeline consisting of four interdependent programs, including macro-based processing and analytical algorithms.

Many organizations continue to rely on SAS softwares which are costly. Migrating these systems to Python often requires significant manual effort for code translation, testing, validation, and documentation. This project explores how Agentic AI can help automate portions of that workflow while maintaining accuracy and transparency.

A successful solution could provide a reusable framework for migrating legacy SAS workflows, reducing modernization effort, preserving valuable business knowledge, and helping organizations transition to more accessible and scalable Python-based analytics platforms.

---

## 📊 **Data Exploration**

Overall Hospital Quality Star Rating Statistical Analysis System SAS package is used to produce the 
Centers for Medicare & Medicaid Services’ (CMS’s) Overall Hospital Quality Star Rating 
published to Care Compare on Medicare.gov This SAS Pack comprises three main SAS programs and 
one macro file to provide a specified quarter’s group scores, summary scores, and 
star ratings using a simple average of measure scores into group scores, 
a weighted average of group scores into a summary score, and k-means clustering.

The SAS programs and log files can be read by any text reader. SAS datasets can only be opened in SAS environment, or 
can be imported in python using python packages. Since it won't be possible to run the SAS programs outside of SAS 
environment, we have provided all the input and output SAS data files in CSV format along with the SAS log file and HTML
with print out from SAS procedures.

* SAS Programs for migrating to python
  - 0 – Data and Measure Standardization_2025Jul.sas
  - 1 – First Stage_Simple Average of Measure Scores_2025Jul.sas
  - 2 – Second Stage Weighted Average and Categorize Star_2025Jul.sas
  - Star_Macros.sas
* Input data sets
  - alldata_2025jul.csv
  - alldata_2025jul.sas7bdat
* SAS Program Log File
  - SAS_Log.log
* Output Datasets
  - SAS Output data files
    - less100_measure.sas7bdat, measure_average_stddev_2025jul.sas7bdat, national_average_2025jul.sas7bdat,
      outcome_mortality.sas7bdat, outcome_readmission.sas7bdat, outcome_safety.sas7bdat, process.sas7bdat
      ptexp.sas7bdat, star_2025jul.sas7bdat, std_data_2025jul_analysis.sas7bdat 
  - CSV Output data files
    - less100_measure.csv, measure_average_stddev_2025jul.csv, national_average_2025jul.csv, outcome_mortality.csv
      outcome_readmission.csv, outcome_safety.csv, process.csv, ptexp.csv, star_2025jul.csv, std_data_2025jul_analysis.csv
    
## 🧠 Model Development

This project leverages pre-trained Large Language Models (LLMs) within an Agentic AI workflow to automate SAS-to-Python migration.

### Models and Techniques
- Pre-trained Large Language Models (LLMs) for code understanding, code generation, and documentation.
- Agent-based workflow orchestration to coordinate translation, validation, debugging, and documentation tasks.
- Rule-based and programmatic validation techniques to compare SAS and Python outputs.

### Input Features
- SAS source code, including DATA steps, PROC SQL statements, and macro logic.
- Input datasets and intermediate outputs generated throughout the SAS pipeline.
- Validation metrics such as row counts, column statistics, and aggregate measures.

### System Architecture

Everything lives in the `sas_agent/` package: one LangGraph workflow per SAS program, run in pipeline order (program 0 → 1 → 2). For the full description (each agent, the runtime contract, the fix loop, and the saved k-means), see [docs/agent-workflow.md](docs/agent-workflow.md).

```
analyze → translate → save → syntax_check → execute → validate → document → END
                       ▲          │             │          │
                       └── fix ◄──┴─────────────┴──────────┘   (on failure, up to N attempts)
```

| Node | Module | What it does |
|---|---|---|
| analyze / translate | `graph.py`, `prompts/analyze.md`, `prompts/translate.md` | Migrator agent: analyzes the SAS program and its macros, then writes a Python script that follows `prompts/runtime.md` |
| syntax_check | `syntax_checker.py`, `prompts/syntax_check.md` | Static parse/import check (blocks execution on failure), plus an optional LLM line-by-line review (advisory) |
| execute | `executor.py` | Runs the script with `SAS_INPUT_DIR` / `SAS_OUTPUT_DIR` set and checks that every required output was written |
| validate | `validator.py` | Compares each output CSV with `data/Project_1/SAS Output CSV/`: rows, columns, and every cell (numeric within `rtol=1e-6`), with rows aligned on `PROVIDER_ID` / `_STAT_` |
| fix | `prompts/fix.md` | Gets the failure details and rewrites the script, then loops back to `save` |
| document | `documenter.py`, `prompts/document.md` | Writes wiki-style methodology docs that include the validation status |

### Setup

**With [uv](https://docs.astral.sh/uv/) (recommended).** `pyproject.toml` lists the dependencies. `uv.lock` pins their exact versions, and `.python-version` sets the Python version (3.14; the project needs 3.12 or newer).

For using uv for the first time, install uv packages.
```
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Then refresh your path with the following or close and reopen the terminal.
```
$env:Path = "$HOME\.local\bin;$env:Path"
```

```bash
uv sync                                        # creates .venv/ with the locked dependencies and pytest; installs Python if needed
echo "GOOGLE_API_KEY=your-key" > .env          # never commit this file

uv run python -m sas_agent                     # any command below works with `uv run` in front
uv run sas-agent                               # the same, through the installed script entry point
uv run pytest
```

`uv run` syncs `.venv/` with `uv.lock` before each command, so you don't need to activate the environment. To use plain `python` instead, activate it once per shell: `source .venv/bin/activate`. The generated scripts run with the same interpreter as the pipeline, so they get the same packages.

To change dependencies:

```bash
uv add <package>                               # add a runtime dependency (updates pyproject.toml and uv.lock)
uv add --dev <package>                         # add a dev-only dependency (the dev group, like pytest)
uv remove <package>
uv lock --upgrade                              # upgrade everything within the version ranges in pyproject.toml
```

Commit `pyproject.toml` and `uv.lock` together. `requirements.txt` isn't generated from them, so when you change a dependency, update it by hand too.

**With pip.**

```bash
pip install -r requirements.txt               # includes pytest
echo "GOOGLE_API_KEY=your-key" > .env          # never commit this file
```

### How to Run

```bash
python -m sas_agent                            # migrate the whole pipeline
python -m sas_agent program1 program2          # re-run later programs (earlier ones must have run)
python -m sas_agent --validate-only            # re-check existing outputs, no LLM calls
python -m sas_agent --promote fastclus         # save program 2's k-means to sas_agent/verified/ by hand
python -m pytest                               # tests (fake LLM, no API key needed)
```

### Windows Troubleshooting (`UnicodeEncodeError`)
By default, Python on Windows uses `cp1252` text encoding instead of `UTF-8`. When the `document` node writes generated Markdown diagrams or tables containing special characters (such as `│`), Python may raise a `UnicodeEncodeError`.

To fix this, enable UTF-8 mode in PowerShell before running the pipeline:
```powershell
\$env:PYTHONUTF8 = "1"
uv run python -m sas_agent
```

### Sample run with uv:
<img width="1333" height="1089" alt="image" src="https://github.com/user-attachments/assets/8392dd8a-6f60-4b4c-9de9-295d19d74ffa" /><img width="2256" height="264" alt="image" src="https://github.com/user-attachments/assets/28af8167-dee5-4982-ac77-ad9e0b59b72a" />

### Sample snippets comparing SAS and Python:
| Snippet of SAS Code | Snippet of Python Code |
|---|---|
| <img width="1080" height="51" alt="image" src="https://github.com/user-attachments/assets/80cfcb25-0f57-416b-bc5e-b95550d4f25b" /> | <img width="603" height="908" alt="image" src="https://github.com/user-attachments/assets/4239b93a-c15f-4d59-9b11-f2c7228ba100" />| 




### K-means (PROC FASTCLUS)
**K-means (PROC FASTCLUS): read or write.** Program 2 calls `%kmeans`. Before translating it, the pipeline checks `sas_agent/verified/fastclus.py`. The check passes if the `%kmeans` macro is unchanged since the module was saved, and the module still reproduces every star in `STAR_2025JUL.csv`.
- **Check passes:** the generated script imports the saved module (`from fastclus import kmeans_stars`) instead of writing its own k-means.
- **Check fails, or the module breaks while the script runs:** Gemini writes `fastclus()` and `kmeans_stars()` itself. When the program fails validation, the fixer also gets a per-peer-group comparison of the stars with SAS (`kmeans_check.md`).
- **After a new k-means is written:** once it matches every SAS star and the program validates, it is saved as the new `verified/fastclus.py`. The previous version moves to `verified/history/`. Review the change and commit it.

**Is `fastclus.py` kept between runs?** Yes. A reuse run only reads `verified/fastclus.py`, so the file stays byte-for-byte the same. The pipeline writes it in only one place, a write-mode run in which program 2 validates and Gemini's k-means matches every SAS star. The tests work on a temporary copy of `verified/`, so they never change it. A run switches to write mode, and can replace the file, only if:
- the saved module fails while program 2's script runs (import error, or an exception inside `fastclus.py`), or
- the check before translation fails: `%kmeans` in `Star_Macros.sas` changed (whitespace-only changes don't count), or `fastclus.py` / `fastclus.json` is missing or broken.

Either way, the console prints a `k-means: …` line that says which mode the run used and why. To confirm after a run, use `git status sas_agent/verified`: if `fastclus.py` isn't listed as modified, it is unchanged.

Results are written to `migrated/` (git-ignored). `migrated/README.md` gives a status table for each program. `migrated/<program>/` holds `<program>.py`, `analysis.md`, `syntax_review.md`, `validation_report.md`, `documentation.md`, `execution.log`, and `attempts/` (each version of the script plus each fix report). The Python outputs are written to `migrated/output/`.

You can change these settings with environment variables (or in `.env`):
- `SAS_AGENT_MODEL`: the model. Default `google_genai:gemini-3.8-flash`; any LangChain `init_chat_model` string works.
- `SAS_AGENT_MAX_FIXES`: the maximum number of fix attempts. Default 3.
- `SAS_AGENT_LLM_REVIEW=0`: skips the LLM code review.
- `SAS_AGENT_RTOL` / `SAS_AGENT_ATOL`: the numeric tolerances.
- `SAS_AGENT_EXEC_TIMEOUT`: the time limit for running a script.
- `SAS_AGENT_LLM_TIMEOUT` / `SAS_AGENT_LLM_RETRIES`: the time limit and retries for one Gemini call. Defaults 600s and 1.
- `SAS_AGENT_LIGHT_THINKING`: Gemini's thinking level for the code review and the documentation. Default `low`; `""` uses the model default.

> The executor runs LLM-generated code on your machine. Run it inside the Codespace or a container.

---

## 📈 **Results & Key Findings**

### Evaluation Strategy
- Compare translated Python outputs against SAS-generated outputs (ground truth).
- Measure correctness using:
  - Row count agreement
  - Column-level value comparisons
  - Aggregate statistic comparisons
  - Successful execution of the end-to-end pipeline
- Evaluate the quality of generated documentation by verifying that it accurately describes the underlying data processing workflow.

### Success Criteria
- Successful translation and execution of a multi-program SAS pipeline.
- Python outputs closely match SAS outputs with minimal unexplained discrepancies.
- Automated generation of meaningful documentation describing data transformations, processing steps, and analytical procedures.

---

## 📄 **References**
- https://github.com/microsoft/Modernize-your-code-solution-accelerator
- https://stats.oarc.ucla.edu/sas/seminars/sas-programming-basics/

---

## 🙏 **Acknowledgements**
- Thank you to our challenge advisor, Mr. Sameer Desale, and Abt Global for giving us the opportunity to apply our summer learning to real-world problems.
- Thank you to our AI Coach, Mr. Aram Ramos, for guiding our team of fellows from day one, suggesting approaches, and helping us translate our solutions to real-world applications.
