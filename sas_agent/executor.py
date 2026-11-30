"""Executor: runs a translated script under the runtime contract and checks its outputs exist."""

import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from . import config, promote


@dataclass
class ExecutionResult:
    ok: bool
    returncode: int | None
    stdout: str
    stderr: str
    missing_outputs: list[str]

    def summary(self, tail: int = 4000) -> str:
        if self.ok:
            return "Script ran successfully and wrote all required outputs."
        parts = []
        if self.returncode is None:
            parts.append(f"The script timed out after {config.EXECUTION_TIMEOUT}s and was killed.")
        elif self.returncode != 0:
            parts.append(f"The script exited with code {self.returncode}.")
        if self.missing_outputs:
            parts.append("Required output files were not written: " + ", ".join(self.missing_outputs))
        if self.stderr.strip():
            parts.append("stderr (last lines):\n```\n" + self.stderr[-tail:] + "\n```")
        return "\n\n".join(parts)


def output_path(dataset: str, directory: Path | None = None) -> Path | None:
    """Locate <DATASET>.csv in `directory`, tolerating filename case differences."""
    directory = directory or config.RUN_OUTPUT_DIR
    exact = directory / f"{dataset}.csv"
    if exact.exists():
        return exact
    for p in directory.glob("*.csv"):
        if p.stem.upper() == dataset.upper():
            return p
    return None


def run_script(script: Path, outputs: list[str]) -> ExecutionResult:
    """Run `script` with SAS_INPUT_DIR/SAS_OUTPUT_DIR set, in its own folder.

    Note: this executes LLM-generated code with your user's permissions. Review the code
    (or run inside a container/Codespace) if that matters for your environment.
    """
    config.RUN_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    # Remove stale outputs of this program so a previous run can't mask a failure.
    for dataset in outputs:
        if (old := output_path(dataset)) is not None:
            old.unlink()

    env = {
        **os.environ,
        "SAS_INPUT_DIR": str(config.SAS_INPUT_DIR),
        "SAS_OUTPUT_DIR": str(config.RUN_OUTPUT_DIR),
        # Lets a script `from fastclus import kmeans_stars` (the verified k-means).
        "PYTHONPATH": os.pathsep.join(
            [str(promote.VERIFIED_DIR)] + ([os.environ["PYTHONPATH"]] if os.environ.get("PYTHONPATH") else [])
        ),
    }
    try:
        proc = subprocess.run(
            [sys.executable, script.name],
            cwd=script.parent,
            env=env,
            capture_output=True,
            text=True,
            timeout=config.EXECUTION_TIMEOUT,
        )
        returncode, stdout, stderr = proc.returncode, proc.stdout, proc.stderr
    except subprocess.TimeoutExpired as e:
        returncode = None
        stdout = e.stdout.decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        stderr = e.stderr.decode(errors="replace") if isinstance(e.stderr, bytes) else (e.stderr or "")

    missing = [d for d in outputs if output_path(d) is None]
    return ExecutionResult(returncode == 0 and not missing, returncode, stdout, stderr, missing)
