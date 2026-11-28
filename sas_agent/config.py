"""Paths, model settings, and the registry of SAS programs in the pipeline.

This is the single settings module for every agent (migrator, syntax checker,
executor, validator/fixer, documenter).
"""

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parent.parent

# Load secrets (e.g. GOOGLE_API_KEY) from <repo>/.env. Variables already set in the
# environment (such as Codespaces secrets) take precedence over the file.
load_dotenv(REPO_ROOT / ".env")

DATA_DIR = REPO_ROOT / "data" / "Project_1"
SAS_PROGRAMS_DIR = DATA_DIR / "SAS Programs"
MACROS_FILE = SAS_PROGRAMS_DIR / "Star_Macros.sas"

# SAS library HC: input data the generated scripts read (alldata_2025jul.csv).
SAS_INPUT_DIR = Path(os.getenv("SAS_INPUT_DIR", DATA_DIR / "Starrating"))
# Ground truth: the CSV exports of the datasets SAS wrote to library R.
SAS_EXPECTED_DIR = DATA_DIR / "SAS Output CSV"

MIGRATED_DIR = REPO_ROOT / "migrated"  # analysis, code, and reports per program
# SAS library R: where the generated scripts write outputs (shared by all programs,
# so program 1 can read what program 0 wrote).
RUN_OUTPUT_DIR = Path(os.getenv("SAS_OUTPUT_DIR", MIGRATED_DIR / "output"))

# Any LangChain `init_chat_model` string works; "google_genai:" uses the Gemini Developer API
# (reads GOOGLE_API_KEY). Model codes: https://ai.google.dev/gemini-api/docs/models
MODEL = os.getenv("SAS_AGENT_MODEL", "google_genai:gemini-3.8-flash")

# Seconds one LLM call may take before it is abandoned, and how many times a failed or
# timed-out call is retried. The Gemini client's own default is 6 retries, which let one
# stalled call wait for well over an hour without any output.
LLM_TIMEOUT = int(os.getenv("SAS_AGENT_LLM_TIMEOUT", "600"))
LLM_MAX_RETRIES = int(os.getenv("SAS_AGENT_LLM_RETRIES", "1"))
# Gemini thinking level for the lighter LLM steps: the syntax review and the documentation.
# analyze / translate / fix always use the model's default (deepest) thinking. Gemini 3
# models take "low", "medium" or "high" here; gemini-3.8-flash rejects "minimal".
# Set to "" to use the model's default everywhere.
LIGHT_THINKING_LEVEL = os.getenv("SAS_AGENT_LIGHT_THINKING", "low")

# How many times the fixer may rewrite a program before we give up on it.
MAX_FIX_ATTEMPTS = int(os.getenv("SAS_AGENT_MAX_FIXES", "3"))
# Seconds a generated script may run before it is killed.
EXECUTION_TIMEOUT = int(os.getenv("SAS_AGENT_EXEC_TIMEOUT", "600"))
# Whether to also run the LLM line-by-line code review (the static parse check always runs).
LLM_CODE_REVIEW = os.getenv("SAS_AGENT_LLM_REVIEW", "1") != "0"

# Numeric tolerance when comparing Python output to SAS output. The SAS CSV exports
# carry ~10 significant digits, so a relative tolerance of 1e-6 is comfortably loose.
RTOL = float(os.getenv("SAS_AGENT_RTOL", "1e-6"))
ATOL = float(os.getenv("SAS_AGENT_ATOL", "1e-9"))

# Columns that identify a row, used to align SAS and Python rows before comparing.
# The first one present in a dataset is used; datasets with none are compared in order.
KEY_COLUMNS = ["PROVIDER_ID", "_STAT_", "measure_name"]


@dataclass(frozen=True)
class SasProgram:
    id: str
    sas_file: str
    outputs: list[str] = field(default_factory=list)  # dataset names written to library R

    @property
    def path(self) -> Path:
        return SAS_PROGRAMS_DIR / self.sas_file


PROGRAMS = [
    SasProgram(
        "program0",
        "0 - Data and Measure Standardization_2025Jul.sas",
        ["STD_DATA_2025JUL_ANALYSIS", "MEASURE_AVERAGE_STDDEV_2025JUL", "LESS100_MEASURE"],
    ),
    SasProgram(
        "program1",
        "1 - First stage_Simple Average of Measure Scores_2025Jul.sas",
        ["OUTCOME_MORTALITY", "OUTCOME_SAFETY", "OUTCOME_READMISSION", "PTEXP", "PROCESS"],
    ),
    SasProgram(
        "program2",
        "2 - Second Stage_Weighted Average and Categorize Star_2025Jul.sas",
        ["STAR_2025JUL", "NATIONAL_AVERAGE_2025JUL"],
    ),
]


def get_program(program_id: str) -> SasProgram:
    for p in PROGRAMS:
        if p.id == program_id:
            return p
    raise KeyError(f"Unknown program {program_id!r}; choose from {[p.id for p in PROGRAMS]}")


def program_dir(program_id: str) -> Path:
    """migrated/<program_id>/, created on first use."""
    out = MIGRATED_DIR / program_id
    out.mkdir(parents=True, exist_ok=True)
    return out
