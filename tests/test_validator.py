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


def _compare(tmp_path, sas_rows: list[str], py_rows: list[str], col: str = "x"):
    from sas_agent.validator import compare_dataset

    (tmp_path / "sas.csv").write_text("\n".join([f"PROVIDER_ID,{col}"] + sas_rows) + "\n")
    (tmp_path / "py.csv").write_text("\n".join([f"PROVIDER_ID,{col}"] + py_rows) + "\n")
    return compare_dataset("T", tmp_path / "sas.csv", tmp_path / "py.csv")


def test_value_rounding_to_sas_exported_decimals_matches(tmp_path):
    # SAS's PROC MEANS ODS table writes Mean with 6 decimals; Python keeps full precision.
    r = _compare(tmp_path, ["010001,-0.073484", "010005,0.013108"],
                 ["010001,-0.07348350342887427", "010005,0.01310779584368315"])
    assert r.passed and r.rounded_columns == [("x", 6)]


def test_difference_beyond_sas_last_decimal_still_fails(tmp_path):
    r = _compare(tmp_path, ["010001,-0.073484"], ["010001,-0.0734856"])  # rounds to -0.073486
    assert not r.passed


def test_short_value_in_full_precision_column_is_not_loosened(tmp_path):
    # 0.5 sits in a column SAS wrote with 10 decimals, so it is compared at 10, not 1.
    r = _compare(tmp_path, ["010001,0.5", "010005,0.2961102941"], ["010001,0.52", "010005,0.2961102941"])
    assert not r.passed and r.rounded_columns == []


def test_integer_columns_stay_exact(tmp_path):
    r = _compare(tmp_path, ["010001,4566"], ["010001,4566.4"])
    assert not r.passed
