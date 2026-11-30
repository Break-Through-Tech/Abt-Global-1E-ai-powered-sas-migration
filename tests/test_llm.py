import pytest

from sas_agent.llm import extract_python


def test_quoted_sas_block_before_the_code_is_not_taken_as_code():
    # Shape of a real fixer reply: an explanation quoting SAS, then the script.
    reply = (
        "### Root cause\n"
        "1. SAS writes Mean with 6 decimals:\n"
        "   ```sas\n"
        "   ods output summary=new;\n"
        "   ```\n"
        "   so Python must round it. This explanation is long enough to be the longest block "
        "if the fences are paired wrongly. " * 5
        + "\n\n```python\nimport pandas as pd\n\nprint('ok')\n```\n"
    )
    assert extract_python(reply) == "import pandas as pd\n\nprint('ok')\n"


def test_longest_python_block_wins_and_unlabeled_is_a_fallback():
    assert extract_python("```python\na = 1\n```\n```python\na = 1\nb = 2\n```") == "a = 1\nb = 2\n"
    assert extract_python("```\nx = 1\n```") == "x = 1\n"
    assert extract_python("```\nlong unlabeled\nblock\nhere\n```\n```py\nx = 1\n```") == "x = 1\n"


def test_no_code_block_raises():
    with pytest.raises(ValueError):
        extract_python("no code here")
