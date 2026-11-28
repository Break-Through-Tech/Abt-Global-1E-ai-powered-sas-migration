"""Loads the .md prompt templates in this folder and fills their {placeholders}."""

import re
from pathlib import Path

_DIR = Path(__file__).resolve().parent


def _read(name: str) -> str:
    return (_DIR / name).read_text(encoding="utf-8")


SYSTEM = _read("system.md")
ANALYZE = _read("analyze.md")
TRANSLATE = _read("translate.md")
RUNTIME_CONTRACT = _read("runtime.md")
SYNTAX_CHECK = _read("syntax_check.md")
FIX = _read("fix.md")
DOCUMENT = _read("document.md")


def fill(template: str, **values) -> str:
    """Single-pass {name} substitution.

    Unlike str.format, braces that aren't known placeholders (JSON examples, SAS code,
    Python dict literals) are left alone, and inserted values are never re-scanned.
    """
    return re.sub(
        r"\{(\w+)\}",
        lambda m: str(values[m.group(1)]) if m.group(1) in values else m.group(0),
        template,
    )


def format_prior(prior_code: dict[str, str]) -> str:
    """Render earlier programs' translations as context for the current one."""
    if not prior_code:
        return "(none -- this is the first program in the pipeline)"
    return "\n\n".join(
        f"### {program_id}.py\n\n```python\n{code.rstrip()}\n```"
        for program_id, code in prior_code.items()
    )
