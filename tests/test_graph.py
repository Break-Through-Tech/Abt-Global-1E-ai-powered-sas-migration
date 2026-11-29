"""End-to-end tests of the LangGraph workflow with a fake LLM.

The fake "translations" are stub scripts that copy the SAS ground-truth CSVs (optionally
corrupted), so these tests exercise the real save / static check / subprocess execution /
validation / fix-loop / documentation plumbing without calling Gemini.
"""

from sas_agent import config, migrate_program


def stub_script(program_id: str, corrupt: bool = False, crash: bool = False) -> str:
    outputs = config.get_program(program_id).outputs
    lines = [
        "import os",
        "from pathlib import Path",
        "import pandas as pd",
        f"SRC = Path({str(config.SAS_EXPECTED_DIR)!r})",
        "_input = os.environ['SAS_INPUT_DIR']",
        "OUT = Path(os.environ['SAS_OUTPUT_DIR'])",
    ]
    if crash:
        lines.append("raise KeyError('MORT_30_AMI')")
    lines += [
        f"for name in {outputs!r}:",
        "    df = pd.read_csv(SRC / (name + '.csv'), dtype=str, keep_default_na=False)",
    ]
    if corrupt:
        lines.append("    if len(df): df.iloc[0, -1] = '999999'")
    lines.append("    df.to_csv(OUT / (name + '.csv'), index=False)")
    return "```python\n" + "\n".join(lines) + "\n```"


def make_handler(program_id: str, fixes: list[str], translation: str):
    """Route each prompt to a canned reply based on which template it came from."""
    fixes = list(fixes)

    def handler(prompt: str) -> str:
        if "# SAS Program Analysis" in prompt:
            return "Analysis: standardizes measures."
        if prompt.startswith("Translate the SAS program"):
            return translation
        if "# Python Syntax & Semantic Checker Agent" in prompt:
            return "No issues found.\n\nSUMMARY\nStatus:    PASS"
        if "# SAS-to-Python Migration Fixer" in prompt:
            return "=== VALIDATION REPORT ===\n...\n=== CORRECTED PYTHON ===\n" + fixes.pop(0)
        if "# Migration Documentation" in prompt:
            return "# Program docs"
        raise AssertionError("unexpected prompt:\n" + prompt[:300])

    return handler


def test_fix_loop_recovers_from_syntax_then_validation_failure(sandbox, fake_llm, monkeypatch):
    monkeypatch.setattr(config, "MAX_FIX_ATTEMPTS", 3)
    llm = fake_llm(
        make_handler(
            "program0",
            translation="```python\ndef broken(:\n```",
            fixes=[stub_script("program0", corrupt=True), stub_script("program0")],
        )
    )
    state = migrate_program("program0", llm=llm)

    assert state["status"] == "validated"
    assert state["attempts"] == 2
    assert state["agreement"] == 100.0
    out = config.MIGRATED_DIR / "program0"
    for f in ["program0.py", "analysis.md", "syntax_review.md", "validation_report.md", "documentation.md"]:
        assert (out / f).exists(), f
    assert sorted(p.name for p in (out / "attempts").glob("*.py")) == [
        "program0_v0.py", "program0_v1.py", "program0_v2.py",
    ]
    # The SAS code and the failure details reached the LLM.
    analyze_prompt = next(p for p in llm.prompts if "# SAS Program Analysis" in p)
    assert "%keep_hos" in analyze_prompt and "LIBNAME HC" in analyze_prompt
    fix_prompts = [p for p in llm.prompts if "Migration Fixer" in p]
    assert "SyntaxError" in fix_prompts[0]
    assert "999999" in fix_prompts[1] and "FAIL" in fix_prompts[1]


def test_gives_up_after_max_attempts_and_still_documents(sandbox, fake_llm, monkeypatch):
    monkeypatch.setattr(config, "MAX_FIX_ATTEMPTS", 1)
    monkeypatch.setattr(config, "LLM_CODE_REVIEW", False)
    llm = fake_llm(
        make_handler(
            "program1",
            translation=stub_script("program1", crash=True),
            fixes=[stub_script("program1", crash=True)],
        )
    )
    state = migrate_program("program1", llm=llm)

    assert state["status"] == "failed at execution"
    assert state["attempts"] == 1
    assert "KeyError" in state["failure"]
    doc_prompt = next(p for p in llm.prompts if "# Migration Documentation" in p)
    assert "failed at execution" in doc_prompt
    assert (config.MIGRATED_DIR / "program1" / "documentation.md").exists()


def test_new_run_clears_versions_left_by_an_earlier_run(sandbox, fake_llm, monkeypatch):
    monkeypatch.setattr(config, "LLM_CODE_REVIEW", False)
    out = config.program_dir("program0")
    (out / "attempts").mkdir()
    (out / "attempts" / "program0_v1.py").write_text("# from an earlier run")
    (out / "attempts" / "fix_report_1.md").write_text("earlier fix")
    (out / "syntax_review.md").write_text("earlier review")

    llm = fake_llm(make_handler("program0", translation=stub_script("program0"), fixes=[]))
    state = migrate_program("program0", llm=llm)

    assert state["status"] == "validated" and state["attempts"] == 0
    assert sorted(p.name for p in (out / "attempts").iterdir()) == ["program0_v0.py"]
    assert not (out / "syntax_review.md").exists()  # review was off this run
