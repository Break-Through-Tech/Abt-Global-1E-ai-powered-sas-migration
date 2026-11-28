"""Syntax & semantics agent: checks a translated Python program before it is executed.

Two layers:
1. A deterministic static check (does it parse? does it only import allowed libraries?).
   This one gates the pipeline: a failure goes straight to the fixer.
2. An optional LLM line-by-line review against the SAS source (prompts/syntax_check.md).
   Its findings are advisory -- LLM reviews can raise false alarms -- so they are saved as a
   report and handed to the fixer as context, but they don't block execution on their own.
"""

import ast
import re
import sys

from langchain_core.language_models import BaseChatModel

from . import prompts
from .llm import ask

# Top-level modules the runtime contract allows (plus the standard library).
ALLOWED_THIRD_PARTY = {"pandas", "numpy"}


def static_check(code: str, filename: str = "<generated>") -> list[str]:
    """Return a list of blocking problems; empty means the code is OK to run."""
    try:
        tree = ast.parse(code, filename=filename)
    except SyntaxError as e:
        return [f"SyntaxError at {filename}:{e.lineno}:{e.offset}: {e.msg}\n    {(e.text or '').rstrip()}"]

    problems = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            modules = [node.module]
        else:
            continue
        for module in modules:
            top = module.split(".")[0]
            if top not in sys.stdlib_module_names and top not in ALLOWED_THIRD_PARTY:
                problems.append(
                    f"Line {node.lineno}: imports {module!r}, which the runtime contract does not allow "
                    f"(allowed: standard library, {', '.join(sorted(ALLOWED_THIRD_PARTY))})."
                )
    if "SAS_INPUT_DIR" not in code or "SAS_OUTPUT_DIR" not in code:
        problems.append("The script must read SAS_INPUT_DIR and SAS_OUTPUT_DIR from the environment (runtime contract).")
    return problems


def review_status(report: str) -> str:
    """Pull the `Status:` value (PASS / PASS WITH WARNINGS / FAIL) out of an LLM review."""
    m = re.search(r"Status:\s*(PASS WITH WARNINGS|PASS|FAIL)", report)
    return m.group(1) if m else "UNKNOWN"


def llm_review(llm: BaseChatModel, *, python_code: str, python_file: str, **ctx) -> str:
    """Run the LLM code review. `ctx` supplies sas_file, sas_code, and contract."""
    return ask(
        llm,
        prompts.fill(prompts.SYNTAX_CHECK, python_code=python_code, python_file=python_file, **ctx),
    )
