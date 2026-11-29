"""CLI: python -m sas_agent [program0 program1 ...]

    python -m sas_agent                    # migrate the whole pipeline
    python -m sas_agent program1 program2  # re-run some programs (earlier ones must have run)
    python -m sas_agent --validate-only    # re-check existing outputs against SAS, no LLM
"""

import argparse
import os
import sys
import time
from pathlib import Path
from datetime import datetime

from . import config, documenter, promote, validator
from .graph import build_graph, recursion_limit


def _now() -> str:
    return datetime.now().strftime("%H:%M:%S")


def main() -> int:
    ids = [p.id for p in config.PROGRAMS]
    parser = argparse.ArgumentParser(description="Migrate the SAS Star Rating pipeline to Python.")
    parser.add_argument("programs", nargs="*", default=ids, help=f"programs to migrate, in order (default: {ids})")
    parser.add_argument(
        "--validate-only", action="store_true",
        help="only compare the outputs already in the run output folder with the SAS outputs",
    )
    parser.add_argument(
        "--promote", choices=["fastclus"],
        help="save a k-means that matches SAS's stars to sas_agent/verified/ for reuse",
    )
    parser.add_argument(
        "--from", dest="promote_from", type=Path, default=config.MIGRATED_DIR / "program2" / "program2.py",
        help="script to promote from (default: migrated/program2/program2.py)",
    )
    parser.add_argument("--yes", action="store_true", help="with --promote: save without asking")
    args = parser.parse_args()
    if args.promote:
        return promote.promote_fastclus(args.promote_from, assume_yes=args.yes)
    for program_id in args.programs:
        config.get_program(program_id)  # fail fast on typos

    if args.validate_only:
        all_passed = True
        for program_id in args.programs:
            report = validator.validate_program(program_id)
            print(report.to_markdown())
            all_passed &= report.passed
        return 0 if all_passed else 1

    if config.MODEL.startswith("google_genai:") and not (
        os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
    ):
        print("GOOGLE_API_KEY is not set. Add it to .env at the repo root (or as a Codespaces secret).")
        return 2

    # Print progress line by line even when stdout is a pipe or a log file.
    sys.stdout.reconfigure(line_buffering=True)
    app = build_graph()
    # Include already-translated earlier programs as context, even if not re-run this time.
    prior_code: dict[str, str] = {}
    for p in config.PROGRAMS:
        existing = config.MIGRATED_DIR / p.id / f"{p.id}.py"
        if p.id not in args.programs and existing.exists():
            prior_code[p.id] = existing.read_text()

    results = {}
    for program_id in args.programs:
        print(f"{_now()} === Migrating {program_id} with {config.MODEL} ===")
        state = {}
        step_start = time.monotonic()
        for mode, chunk in app.stream(
            {"program_id": program_id, "prior_code": dict(prior_code)},
            {"recursion_limit": recursion_limit()},
            stream_mode=["updates", "values"],
        ):
            if mode == "updates":
                for node, update in chunk.items():
                    note = ""
                    if update and update.get("failed_stage"):
                        note = f" -> FAILED ({update['failed_stage']})"
                    elif node == "validate":
                        note = f" -> PASSED ({update['agreement']:.4f}% agreement)"
                    print(f"{_now()} [{program_id}] {node}{note} ({time.monotonic() - step_start:.0f}s)")
                    step_start = time.monotonic()
            else:
                state = chunk
        results[program_id] = state
        prior_code[program_id] = state["code"]
        print(f"[{program_id}] {state['status']} after {state.get('attempts', 0)} fix(es) -> {state['output_dir']}")

    print("\n" + documenter.write_pipeline_index(results))
    return 0 if all(s["status"] == "validated" for s in results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
