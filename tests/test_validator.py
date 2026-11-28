import pandas as pd
import pytest

from sas_agent import config
from sas_agent.syntax_checker import static_check
from sas_agent.validator import validate_program


def _edit(name: str, fn) -> None:
    """Read a run-output CSV as strings, transform it, and write it back."""
    path = config.RUN_OUTPUT_DIR / f"{name}.csv"
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    fn(df).to_csv(path, index=False)


@pytest.mark.parametrize("program_id", [p.id for p in config.PROGRAMS])
def test_sas_outputs_match_themselves(copy_expected, program_id):
    copy_expected(program_id)
    report = validate_program(program_id)
    assert report.passed, report.to_markdown()
    assert report.agreement == 100.0


def test_row_order_and_column_case_do_not_matter(copy_expected):
    copy_expected("program1")
    _edit("OUTCOME_MORTALITY", lambda df: df.iloc[::-1].rename(columns=str.lower))
    report = validate_program("program1")
    assert report.passed, report.to_markdown()
    mort = report.datasets[0]
    assert mort.case_differences  # reported as a warning, not a failure


def test_float_noise_within_tolerance_passes(copy_expected):
    copy_expected("program0")

    def noise(df):
        col = "MORT_30_AMI"
        df[col] = (pd.to_numeric(df[col]) * (1 + 1e-9)).astype(str)
        return df

    _edit("MEASURE_AVERAGE_STDDEV_2025JUL", noise)
    assert validate_program("program0").passed


def test_detects_wrong_value_missing_column_and_lost_leading_zeros(copy_expected):
    copy_expected("program2")

    def corrupt(df):
        df.loc[0, "Std_Outcomes_Mortality_score"] = "123.456"
        df["PROVIDER_ID"] = df["PROVIDER_ID"].str.lstrip("0")
        return df.drop(columns=["Std_Process_score"])

    _edit("STAR_2025JUL", corrupt)
    report = validate_program("program2")
    star = next(d for d in report.datasets if d.name == "STAR_2025JUL")
    assert not report.passed
    assert star.missing_columns == ["Std_Process_score"]
    assert star.only_in_sas and star.only_in_python  # IDs like 010001 vs 10001
    md = report.to_markdown()
    assert "FAIL" in md and "Std_Process_score" in md


def test_detects_value_mismatch_with_examples(copy_expected):
    copy_expected("program0")

    def bump(df):
        df.loc[df["_STAT_"] == "MEAN", "MORT_30_AMI"] = "0.5"
        return df

    _edit("MEASURE_AVERAGE_STDDEV_2025JUL", bump)
    report = validate_program("program0")
    ds = next(d for d in report.datasets if d.name == "MEASURE_AVERAGE_STDDEV_2025JUL")
    assert [m.column for m in ds.mismatches] == ["MORT_30_AMI"]
    assert ds.mismatches[0].examples[0][0] == "MEAN"  # aligned on the _STAT_ key
    assert 0 < report.agreement < 100


def test_missing_output_file(copy_expected):
    copy_expected("program0")
    (config.RUN_OUTPUT_DIR / "LESS100_MEASURE.csv").unlink()
    report = validate_program("program0")
    assert not report.passed
    assert "did not write" in report.to_markdown()


def test_static_check():
    good = "import os\nimport pandas as pd\nos.environ['SAS_INPUT_DIR']; os.environ['SAS_OUTPUT_DIR']\n"
    assert static_check(good) == []
    assert "SyntaxError" in static_check("def f(:\n")[0]
    assert any("sklearn" in p for p in static_check(good + "from sklearn.cluster import KMeans\n"))
    assert any("SAS_OUTPUT_DIR" in p for p in static_check("import pandas\n"))


@pytest.mark.parametrize(
    "snippet",
    [
        "import random\n",
        "from random import choice\n",
        "import numpy as np\nnp.random.seed(42)\n",
        "import numpy as xp\nrng = xp.random.default_rng(0)\n",
        "import numpy\nnumpy.random.rand(5)\n",
        "from numpy import random\n",
        "from numpy.random import RandomState\n",
        "import numpy.random\n",
    ],
)
def test_static_check_rejects_randomness(snippet):
    code = "import os\nos.environ['SAS_INPUT_DIR']; os.environ['SAS_OUTPUT_DIR']\n" + snippet
    problems = static_check(code)
    assert any("randomness" in p for p in problems), problems


def test_static_check_allows_deterministic_numpy():
    code = (
        "import os\nimport numpy as np\n"
        "os.environ['SAS_INPUT_DIR']; os.environ['SAS_OUTPUT_DIR']\n"
        "centers = np.array([1.0, 2.0])\nrandom_note = 'random'  # a name, not the module\n"
    )
    assert static_check(code) == []
