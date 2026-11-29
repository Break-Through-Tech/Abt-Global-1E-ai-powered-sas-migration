import json

import pytest

from sas_agent import promote
from sas_agent.fastclus_check import check_kmeans_stars, extract_kmeans

from test_fastclus import REFERENCE

# A generated script around the reference k-means: data-handling code and an unused
# import that must not be copied into the verified module.
SCRIPT = (
    "import os\n" + REFERENCE.replace("import pandas as pd\n", "import pandas as pd\nimport json\n")
    + "\n\ndef main():\n    df = pd.read_csv(os.environ['SAS_INPUT_DIR'])\n    json.dumps({})\n"
    + "\n\nif __name__ == '__main__':\n    main()\n"
)


def test_promote_keeps_only_the_kmeans_and_passes(tmp_path):
    src = tmp_path / "program2.py"
    src.write_text(SCRIPT)
    assert promote.promote_fastclus(src, assume_yes=True, verified_dir=tmp_path / "verified") == 0

    module = (tmp_path / "verified" / "fastclus.py").read_text()
    assert "def fastclus(" in module and "def kmeans_stars(" in module
    assert "def main(" not in module and "import os" not in module and "import json" not in module
    assert check_kmeans_stars(extract_kmeans(module)["kmeans_stars"]).passed

    meta = json.loads((tmp_path / "verified" / "fastclus.json").read_text())
    assert meta["kmeans_macro_sha256"] == promote.kmeans_macro_hash()
    assert meta["check"].startswith("k-means check PASSED")


def test_helpers_called_by_the_kmeans_are_included(tmp_path):
    code = REFERENCE.replace(
        "    rank = np.argsort(np.argsort(centers)) + 1",
        "    rank = _rank(centers)",
    ) + "\n\ndef _rank(centers):\n    return np.argsort(np.argsort(centers)) + 1\n\n\ndef unused():\n    pass\n"
    module = promote.build_module(code, "header")
    assert "def _rank(" in module and "def unused(" not in module


def test_kmeans_that_does_not_match_sas_is_refused(tmp_path):
    src = tmp_path / "program2.py"
    src.write_text(SCRIPT.replace("strict=1)", "strict=None)"))
    assert promote.promote_fastclus(src, assume_yes=True, verified_dir=tmp_path / "verified") == 1
    assert not (tmp_path / "verified").exists()


def test_declining_the_prompt_saves_nothing(tmp_path, monkeypatch):
    src = tmp_path / "program2.py"
    src.write_text(SCRIPT)
    monkeypatch.setattr("builtins.input", lambda _: "n")
    assert promote.promote_fastclus(src, verified_dir=tmp_path / "verified") == 1
    assert not (tmp_path / "verified").exists()


def test_macro_hash_ignores_whitespace_but_not_code_changes(monkeypatch, tmp_path):
    original = promote.kmeans_macro_hash()
    macro = promote.kmeans_macro_source()
    macros = tmp_path / "Star_Macros.sas"
    monkeypatch.setattr(promote.config, "MACROS_FILE", macros)

    macros.write_text("\n\n" + macro.replace("\t", "        ").replace("\n", "\n\n"))
    assert promote.kmeans_macro_hash() == original

    macros.write_text(macro.replace("strict=1", "strict=2"))
    assert promote.kmeans_macro_hash() != original


@pytest.mark.skipif(not (promote.VERIFIED_DIR / "fastclus.py").exists(), reason="nothing promoted yet")
def test_promoted_kmeans_still_matches_sas_and_its_macro():
    module = (promote.VERIFIED_DIR / "fastclus.py").read_text()
    report = check_kmeans_stars(extract_kmeans(module, "verified/fastclus.py")["kmeans_stars"])
    assert report.passed, report.summary()
    meta = json.loads((promote.VERIFIED_DIR / "fastclus.json").read_text())
    assert meta["kmeans_macro_sha256"] == promote.kmeans_macro_hash(), (
        "%kmeans in Star_Macros.sas changed since fastclus was promoted; re-generate and re-promote it"
    )
