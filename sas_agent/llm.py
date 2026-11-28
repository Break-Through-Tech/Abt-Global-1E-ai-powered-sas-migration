"""Shared LLM helpers used by every agent node."""

import re

from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from . import config, prompts

# Gemini finish reasons that mean the response is unusable.
_BLOCKED = {"SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII"}


def build_llm() -> BaseChatModel:
    """Create the chat model used by every LLM node.

    - config.MODEL is "provider:model", e.g. "google_genai:gemini-3.8-flash". init_chat_model
      builds the matching LangChain class, so switching models/providers only means changing
      that string (or the SAS_AGENT_MODEL env var).
    - The API key is not passed here: ChatGoogleGenerativeAI reads GOOGLE_API_KEY from the
      environment, which config.py fills from .env via load_dotenv().
    - Creating the object makes no network call; a bad key or model name only fails on the
      first .invoke().
    - build_graph(llm=...) accepts any other chat model instead (e.g. a fake one for tests).
    """
    # Long prompts + long scripts with thinking can take minutes; don't time out early.
    return init_chat_model(config.MODEL, timeout=900)


def ask(llm: BaseChatModel, prompt: str) -> str:
    response = llm.invoke([SystemMessage(prompts.SYSTEM), HumanMessage(prompt)])
    finish_reason = response.response_metadata.get("finish_reason")
    if finish_reason in _BLOCKED:
        raise RuntimeError(f"Model blocked the response (finish_reason={finish_reason})")
    if finish_reason == "MAX_TOKENS":
        raise RuntimeError("Model hit its output token limit; the response is truncated.")
    return response.text


def extract_python(text: str) -> str:
    """Return the longest ```python fenced block in an LLM reply."""
    blocks = re.findall(r"```(?:python|py)?[ \t]*\n(.*?)```", text, flags=re.DOTALL)
    if not blocks:
        raise ValueError("Model response contained no ```python code block")
    return max(blocks, key=len).strip() + "\n"
