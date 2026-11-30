import shutil
from typing import Any, Callable

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from sas_agent import config, promote


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    """Point migrated/ and the run output folder at a temp dir."""
    monkeypatch.setattr(config, "MIGRATED_DIR", tmp_path / "migrated")
    monkeypatch.setattr(config, "RUN_OUTPUT_DIR", tmp_path / "migrated" / "output")
    config.RUN_OUTPUT_DIR.mkdir(parents=True)
    # A copy of sas_agent/verified/, so tests never overwrite the committed k-means.
    verified = tmp_path / "verified"
    if promote.VERIFIED_DIR.exists():
        shutil.copytree(promote.VERIFIED_DIR, verified, ignore=shutil.ignore_patterns("__pycache__"))
    else:
        verified.mkdir()
    monkeypatch.setattr(promote, "VERIFIED_DIR", verified)
    return tmp_path


@pytest.fixture
def copy_expected(sandbox):
    """Copy the SAS ground-truth CSVs of a program into the run output folder."""

    def _copy(program_id: str) -> None:
        for name in config.get_program(program_id).outputs:
            shutil.copy(config.SAS_EXPECTED_DIR / f"{name}.csv", config.RUN_OUTPUT_DIR / f"{name}.csv")

    return _copy


class RoutedFakeLLM(BaseChatModel):
    """Fake chat model: `handler(prompt) -> reply`, so tests don't depend on call order."""

    handler: Any
    prompts: list = []

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        prompt = messages[-1].content
        self.prompts.append(prompt)
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=self.handler(prompt)))])

    @property
    def _llm_type(self) -> str:
        return "routed-fake"


@pytest.fixture
def fake_llm() -> Callable[[Callable[[str], str]], RoutedFakeLLM]:
    return lambda handler: RoutedFakeLLM(handler=handler, prompts=[])
