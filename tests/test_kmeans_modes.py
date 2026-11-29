"""Read-or-write k-means: reuse the verified module, or have Gemini write (and save) one."""

import json

from test_fastclus import REFERENCE
from test_graph import make_handler, stub_script

from sas_agent import config, executor, kmeans, migrate_program, promote
from sas_agent.syntax_checker import static_check


def reuse_script() -> str:
    """Program 2 stub that imports the verified k-means and copies SAS's outputs."""
    body = stub_script("program2").removeprefix("```python\n")
    return "```python\nfrom fastclus import kmeans_stars\n" + body


def write_script() -> str:
    """Program 2 stub that defines its own (correct) k-means and copies SAS's outputs."""
    body = stub_script("program2").removeprefix("```python\n").removesuffix("```")
    return "```python\n" + REFERENCE + "\n" + body + "```"


# ---- mode choice ---------------------------------------------------------------------

def test_only_programs_calling_kmeans_get_a_mode(sandbox):
    assert kmeans.choose_mode("program0") == (None, "")
    assert kmeans.choose_mode("program2")[0] == kmeans.REUSE


def test_write_mode_when_missing_or_macro_changed(sandbox):
    meta_path = promote.VERIFIED_DIR / "fastclus.json"
    meta = json.loads(meta_path.read_text())
    meta_path.write_text(json.dumps({**meta, "kmeans_macro_sha256": "0" * 64}))
    mode, reason = kmeans.choose_mode("program2")
    assert mode == kmeans.WRITE and "changed" in reason

    (promote.VERIFIED_DIR / "fastclus.py").unlink()
    assert kmeans.choose_mode("program2") == (kmeans.WRITE, "no verified k-means yet")


def test_write_mode_when_verified_module_no_longer_matches_sas(sandbox):
    path = promote.VERIFIED_DIR / "fastclus.py"
    path.write_text(path.read_text().replace("strict=1.0", "strict=None"))
    mode, reason = kmeans.choose_mode("program2")
    assert mode == kmeans.WRITE and "no longer matches" in reason


# ---- static check and executor ---------------------------------------------------------

def test_static_check_per_mode():
    code = stub_script("program2").strip("`").removeprefix("python\n")
    importing = "from fastclus import kmeans_stars\n" + code
    assert static_check(importing, kmeans_mode=kmeans.REUSE) == []
    assert any("fastclus" in p for p in static_check(importing, kmeans_mode=kmeans.WRITE))
    assert any("requires importing" in p for p in static_check(code, kmeans_mode=kmeans.REUSE))
    redefining = importing + "\ndef kmeans_stars(df, score_col='summary_score'):\n    pass\n"
    assert any("defines kmeans_stars" in p for p in static_check(redefining, kmeans_mode=kmeans.REUSE))


def test_scripts_can_import_the_verified_module(sandbox, tmp_path):
    script = tmp_path / "s.py"
    script.write_text("from fastclus import kmeans_stars, fastclus\nprint(kmeans_stars.__module__)\n")
    result = executor.run_script(script, [])
    assert result.ok, result.stderr
    assert "fastclus" in result.stdout


# ---- end to end with a fake LLM --------------------------------------------------------

def test_reuse_mode_imports_the_verified_module(sandbox, fake_llm, monkeypatch):
    monkeypatch.setattr(config, "LLM_CODE_REVIEW", False)
    before = (promote.VERIFIED_DIR / "fastclus.py").read_text()
    llm = fake_llm(make_handler("program2", translation=reuse_script(), fixes=[]))
    state = migrate_program("program2", llm=llm)

    assert state["status"] == "validated" and state["attempts"] == 0
    assert state["kmeans_mode"] == kmeans.REUSE
    translate_prompt = next(p for p in llm.prompts if p.startswith("Translate the SAS program"))
    assert "use the verified module" in translate_prompt and "from fastclus import kmeans_stars" in translate_prompt
    assert (promote.VERIFIED_DIR / "fastclus.py").read_text() == before  # nothing re-saved


def test_write_mode_saves_the_new_kmeans_and_keeps_the_old_one(sandbox, fake_llm, monkeypatch):
    monkeypatch.setattr(config, "LLM_CODE_REVIEW", False)
    meta_path = promote.VERIFIED_DIR / "fastclus.json"
    meta_path.write_text(json.dumps({**json.loads(meta_path.read_text()), "kmeans_macro_sha256": "old"}))
    llm = fake_llm(make_handler("program2", translation=write_script(), fixes=[]))
    state = migrate_program("program2", llm=llm)

    assert state["status"] == "validated"
    assert state["kmeans_mode"] == kmeans.WRITE
    translate_prompt = next(p for p in llm.prompts if p.startswith("Translate the SAS program"))
    assert "implement it" in translate_prompt
    assert "saved the new k-means" in state["kmeans_note"]
    new_meta = json.loads(meta_path.read_text())
    assert new_meta["kmeans_macro_sha256"] == promote.kmeans_macro_hash()
    assert "strict=1)" in (promote.VERIFIED_DIR / "fastclus.py").read_text()  # the REFERENCE version
    history = promote.VERIFIED_DIR / "history"
    assert len([p for p in history.glob("fastclus_*.py") if "_source_" not in p.name]) == 1  # the old module
    # The whole script it came from is kept, since migrated/ is overwritten by later runs.
    source_copy = promote.VERIFIED_DIR / new_meta["source_copy"]
    assert source_copy.read_text() == (config.MIGRATED_DIR / "program2" / "program2.py").read_text()
    assert kmeans.choose_mode("program2")[0] == kmeans.REUSE  # the next run reuses it


def test_broken_verified_module_switches_to_write_mode(sandbox, fake_llm, monkeypatch):
    monkeypatch.setattr(config, "LLM_CODE_REVIEW", False)
    broken = "```python\nfrom fastclus import no_such_function\n" + reuse_script().split("\n", 2)[2]
    llm = fake_llm(make_handler("program2", translation=broken, fixes=[write_script()]))
    state = migrate_program("program2", llm=llm)

    assert state["status"] == "validated" and state["attempts"] == 1
    assert state["kmeans_mode"] == kmeans.WRITE
    fix_prompt = next(p for p in llm.prompts if "Migration Fixer" in p)
    assert "Implement fastclus() and kmeans_stars() yourself" in fix_prompt
    assert "implement it" in fix_prompt  # the contract switched too
    assert "saved the new k-means" in state["kmeans_note"]


def test_kmeans_mismatch_reaches_the_fixer(sandbox, fake_llm, monkeypatch):
    monkeypatch.setattr(config, "LLM_CODE_REVIEW", False)
    (promote.VERIFIED_DIR / "fastclus.py").unlink()
    wrong = write_script().replace("strict=1)", "strict=None)").replace(
        "df.to_csv(OUT", "df.iloc[:1, -1:] = '9' if name == 'STAR_2025JUL' else df.iloc[:1, -1:]\n    df.to_csv(OUT"
    )
    llm = fake_llm(make_handler("program2", translation=wrong, fixes=[write_script()]))
    state = migrate_program("program2", llm=llm)

    fix_prompt = next(p for p in llm.prompts if "Migration Fixer" in p)
    assert "K-means check" in fix_prompt and "k-means check FAILED" in fix_prompt
    assert state["status"] == "validated"
    assert (promote.VERIFIED_DIR / "fastclus.py").exists()
