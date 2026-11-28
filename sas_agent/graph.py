"""LangGraph workflow for migrating one SAS program:

    analyze -> translate -> save -> syntax_check -> execute -> validate -> document -> END
                             ^          |              |          |
                             |          +-- on failure, while attempts remain: fix
                             +---------------------------------------------- fix

- analyze / translate   Migrator agent (PR #11): SAS -> analysis.md -> <id>.py
- syntax_check          Syntax & semantics agent (PR #16): static parse/import check
                        (blocking) + optional LLM review (advisory)
- execute               Runs the script under the runtime contract
- validate              Validator (PR #14): compares every output CSV against SAS
- fix                   Fixer (PR #14's prompt): rewrites the script from the failure details
- document              Documentation agent (PR #15): documentation.md

When attempts run out, the program still gets documented, with a failed status.
"""

from typing import TypedDict

from langchain_core.language_models import BaseChatModel
from langgraph.graph import END, START, StateGraph

from . import config, documenter, executor, prompts, syntax_checker, validator
from .llm import ask, build_llm, extract_python


class MigrationState(TypedDict, total=False):
    program_id: str
    prior_code: dict[str, str]  # program_id -> translated Python code of earlier programs
    analysis: str
    code: str
    output_dir: str
    attempts: int  # fixes applied so far
    failed_stage: str | None  # "syntax" | "execution" | "validation" | None
    failure: str  # details of the latest failure, for the fixer
    review: str  # latest LLM code review (advisory)
    validation: str  # latest validation report (markdown)
    agreement: float  # % of SAS cells reproduced
    status: str  # final: "validated" or "failed at <stage>"


def recursion_limit() -> int:
    """LangGraph step budget: 6 nodes for the first pass + 5 per fix loop, with headroom."""
    return 12 + 6 * config.MAX_FIX_ATTEMPTS


def build_graph(llm: BaseChatModel | None = None, light_llm: BaseChatModel | None = None):
    """Define the nodes, wire them together, and compile the workflow into a runnable app.

    The nodes are defined inside this function so they can use `llm` and `macros` directly
    (a closure); that keeps the model out of the state and lets tests pass in a fake model.

    `llm` does the hard work (analyze, translate, fix). `light_llm` does the syntax review
    and the documentation with less thinking (config.LIGHT_THINKING_LEVEL); it defaults to
    `llm` when a model is passed in.
    """
    if light_llm is None:
        light_llm = llm or build_llm(config.LIGHT_THINKING_LEVEL or None)
    llm = llm or build_llm()
    # Every SAS program %INCLUDEs Star_Macros.sas, so the model needs it to understand
    # macro calls like %keep_hos. Read once and reused for every prompt.
    macros = config.MACROS_FILE.read_text(errors="replace")

    def ctx(state: MigrationState) -> dict:
        """Values for the {placeholders} shared by the prompt templates."""
        program = config.get_program(state["program_id"])
        return dict(
            sas_file=program.sas_file,
            sas_code=program.path.read_text(errors="replace"),
            macros=macros,
            contract=prompts.fill(prompts.RUNTIME_CONTRACT, outputs=", ".join(program.outputs)),
            prior=prompts.format_prior(state.get("prior_code", {})),
        )

    def out_dir(state: MigrationState):
        return config.program_dir(state["program_id"])

    def script_path(state: MigrationState):
        return out_dir(state) / f"{state['program_id']}.py"

    # ---- Migrator ---------------------------------------------------------------------

    def analyze(state: MigrationState) -> dict:
        analysis = ask(llm, prompts.fill(prompts.ANALYZE, **ctx(state)))
        # Written immediately so it can be read while translate runs, and survives a failure.
        (out_dir(state) / "analysis.md").write_text(analysis)
        return {"analysis": analysis, "attempts": 0}

    def translate(state: MigrationState) -> dict:
        reply = ask(llm, prompts.fill(prompts.TRANSLATE, analysis=state["analysis"], **ctx(state)))
        return {"code": extract_python(reply)}

    def save(state: MigrationState) -> dict:
        script_path(state).write_text(state["code"])
        # Keep every version so you can diff what the fixer changed.
        history = out_dir(state) / "attempts"
        history.mkdir(exist_ok=True)
        (history / f"{state['program_id']}_v{state.get('attempts', 0)}.py").write_text(state["code"])
        return {"output_dir": str(out_dir(state))}

    # ---- Checks (each sets failed_stage to None on success) ---------------------------

    def syntax_check(state: MigrationState) -> dict:
        problems = syntax_checker.static_check(state["code"], script_path(state).name)
        update: dict = {"failed_stage": None, "review": "(LLM review not run)"}
        if config.LLM_CODE_REVIEW and not problems:
            review = syntax_checker.llm_review(
                light_llm, python_code=state["code"], python_file=script_path(state).name, **ctx(state)
            )
            (out_dir(state) / "syntax_review.md").write_text(review)
            update["review"] = review
        if problems:
            update.update(failed_stage="syntax", failure="Static check failed:\n- " + "\n- ".join(problems))
        return update

    def execute(state: MigrationState) -> dict:
        program = config.get_program(state["program_id"])
        result = executor.run_script(script_path(state), program.outputs)
        (out_dir(state) / "execution.log").write_text(
            f"returncode: {result.returncode}\n\n--- stdout ---\n{result.stdout}\n--- stderr ---\n{result.stderr}"
        )
        if result.ok:
            return {"failed_stage": None}
        return {"failed_stage": "execution", "failure": result.summary()}

    def validate(state: MigrationState) -> dict:
        report = validator.validate_program(state["program_id"])
        text = report.to_markdown()
        (out_dir(state) / "validation_report.md").write_text(text)
        update = {"validation": text, "agreement": report.agreement, "failed_stage": None}
        if not report.passed:
            update.update(failed_stage="validation", failure=text)
        return update

    # ---- Fixer & documentation --------------------------------------------------------

    def fix(state: MigrationState) -> dict:
        attempt = state.get("attempts", 0) + 1
        reply = ask(
            llm,
            prompts.fill(
                prompts.FIX,
                failed_stage=state["failed_stage"],
                attempt=attempt,
                max_attempts=config.MAX_FIX_ATTEMPTS,
                failure=state["failure"],
                review=state.get("review", "(none)"),
                analysis=state["analysis"],
                python_code=state["code"],
                **ctx(state),
            ),
        )
        (out_dir(state) / "attempts" / f"fix_report_{attempt}.md").write_text(reply)
        return {"code": extract_python(reply), "attempts": attempt}

    def document(state: MigrationState) -> dict:
        stage = state.get("failed_stage")
        status = "validated" if stage is None else f"failed at {stage}"
        validation = state.get("validation") or f"Validation did not run: the script failed at {stage}.\n\n{state.get('failure', '')}"
        doc = documenter.document_program(
            light_llm,
            python_code=state["code"],
            analysis=state["analysis"],
            validation=f"Final status: {status} after {state.get('attempts', 0)} fix attempt(s).\n\n{validation}",
            **ctx(state),
        )
        (out_dir(state) / "documentation.md").write_text(doc)
        return {"status": status}

    def route(next_node: str):
        """After a check: continue on success, else fix while attempts remain, else document."""

        def _route(state: MigrationState) -> str:
            if state.get("failed_stage") is None:
                return next_node
            if state.get("attempts", 0) < config.MAX_FIX_ATTEMPTS:
                return "fix"
            return "document"

        return _route

    graph = StateGraph(MigrationState)
    for name, fn in [
        ("analyze", analyze), ("translate", translate), ("save", save),
        ("syntax_check", syntax_check), ("execute", execute), ("validate", validate),
        ("fix", fix), ("document", document),
    ]:
        graph.add_node(name, fn)

    graph.add_edge(START, "analyze")
    graph.add_edge("analyze", "translate")
    graph.add_edge("translate", "save")
    graph.add_edge("save", "syntax_check")
    graph.add_conditional_edges("syntax_check", route("execute"), ["execute", "fix", "document"])
    graph.add_conditional_edges("execute", route("validate"), ["validate", "fix", "document"])
    graph.add_conditional_edges("validate", route("document"), ["document", "fix"])
    graph.add_edge("fix", "save")
    graph.add_edge("document", END)
    return graph.compile()
