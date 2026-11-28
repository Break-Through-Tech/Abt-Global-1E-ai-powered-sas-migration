"""Agentic SAS-to-Python migration built on LangGraph."""

from langchain_core.language_models import BaseChatModel

from .config import PROGRAMS, SasProgram, get_program
from .graph import MigrationState, build_graph, recursion_limit


def migrate_program(
    program_id: str,
    prior_code: dict[str, str] | None = None,
    llm: BaseChatModel | None = None,
    graph=None,
) -> MigrationState:
    """Analyze, translate, check, run, validate, fix, and document one SAS program.

    Args:
        program_id: ID of the SAS program to migrate (see PROGRAMS).
        prior_code: Previously translated Python programs, used as context.
        llm: Optional chat model (defaults to config.MODEL).
        graph: Optional pre-built graph, to reuse across programs.

    Returns:
        Final LangGraph state: analysis, code, validation report, agreement, status, ...
    """
    graph = graph or build_graph(llm)
    initial_state: MigrationState = {"program_id": program_id, "prior_code": prior_code or {}}
    return graph.invoke(initial_state, {"recursion_limit": recursion_limit()})


def migrate_all(llm: BaseChatModel | None = None) -> dict[str, MigrationState]:
    """Migrate all registered SAS programs in pipeline order.

    Passes previously translated programs to subsequent migrations so they can reference
    earlier code; later programs read earlier programs' outputs from config.RUN_OUTPUT_DIR.
    """
    graph = build_graph(llm)
    results: dict[str, MigrationState] = {}
    prior_code: dict[str, str] = {}
    for program in PROGRAMS:
        result = migrate_program(program.id, prior_code, graph=graph)
        results[program.id] = result
        prior_code[program.id] = result["code"]
    return results


__all__ = [
    "PROGRAMS",
    "SasProgram",
    "get_program",
    "MigrationState",
    "build_graph",
    "migrate_program",
    "migrate_all",
]
