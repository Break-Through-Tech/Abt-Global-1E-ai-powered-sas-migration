"""Shared LLM helpers used by every agent node."""

import re
import time

from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from . import config, prompts

# Gemini finish reasons that mean the response is unusable.
_BLOCKED = {"SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII"}


def build_llm(thinking_level: str | None = None) -> BaseChatModel:
    """Create the chat model used by every LLM node.

    - config.MODEL is "provider:model", e.g. "google_genai:gemini-3.8-flash". init_chat_model
      builds the matching LangChain class, so switching models/providers only means changing
      that string (or the SAS_AGENT_MODEL env var).
    - The API key is not passed here: ChatGoogleGenerativeAI reads GOOGLE_API_KEY from the
      environment, which config.py fills from .env via load_dotenv().
    - Creating the object makes no network call; a bad key or model name only fails on the
      first .invoke().
    - build_graph(llm=...) accepts any other chat model instead (e.g. a fake one for tests).
    - thinking_level ("low" / "medium" / "high") limits how long Gemini thinks before
      answering; None keeps the model's default.
    """
    kwargs: dict = dict(timeout=config.LLM_TIMEOUT, max_retries=config.LLM_MAX_RETRIES)
    if config.MODEL.startswith("google_genai:"):
        # Stream Gemini's thinking too, so a long call shows progress instead of silence.
        # response.text still returns only the answer, not the thoughts.
        kwargs["include_thoughts"] = True
        if thinking_level:
            kwargs["thinking_level"] = thinking_level
    return init_chat_model(config.MODEL, **kwargs)


PROGRESS_EVERY = 15  # seconds between progress lines while a call streams


def _block_kinds(chunk) -> set[str]:
    if isinstance(chunk.content, list):
        return {b.get("type", "text") if isinstance(b, dict) else "text" for b in chunk.content}
    return {"text"} if chunk.content else set()


def ask(llm: BaseChatModel, prompt: str) -> str:
    """Send one prompt, streaming the reply and printing a progress line every few seconds."""
    start = last_print = time.monotonic()
    response = None
    thinking_chunks = 0
    for chunk in llm.stream([SystemMessage(prompts.SYSTEM), HumanMessage(prompt)]):
        response = chunk if response is None else response + chunk
        if "thinking" in _block_kinds(chunk):
            thinking_chunks += 1
        now = time.monotonic()
        if now - last_print >= PROGRESS_EVERY:
            written = len(response.text)
            phase = f"writing ({written:,} chars)" if written else f"thinking ({thinking_chunks} chunks)"
            print(f"    [llm] {now - start:4.0f}s {phase}", flush=True)
            last_print = now
    if response is None:
        raise RuntimeError("Model returned an empty response stream")

    usage = response.usage_metadata or {}
    reasoning = (usage.get("output_token_details") or {}).get("reasoning", 0)
    print(
        f"    [llm] done in {time.monotonic() - start:.0f}s: {usage.get('input_tokens', '?')} in, "
        f"{usage.get('output_tokens', '?')} out ({reasoning} of them thinking)",
        flush=True,
    )
    finish_reason = response.response_metadata.get("finish_reason")
    if finish_reason in _BLOCKED:
        raise RuntimeError(f"Model blocked the response (finish_reason={finish_reason})")
    if finish_reason == "MAX_TOKENS":
        raise RuntimeError("Model hit its output token limit; the response is truncated.")
    return response.text


def extract_python(text: str) -> str:
    """Return the longest ```python fenced block in an LLM reply.

    Fences are read line by line, so a closing ``` of another block (e.g. a quoted ```sas
    snippet in the explanation) is never mistaken for the start of the code. Unlabeled
    blocks are used only when there is no ```python / ```py block.
    """
    blocks: dict[str, list[str]] = {"python": [], "": []}
    lang, lines, fence = None, [], ""
    for line in text.splitlines():
        m = re.match(r"^\s*(`{3,})\s*([\w+-]*)\s*$", line)
        if lang is None:
            if m:
                fence, lang, lines = m.group(1), m.group(2).lower(), []
        elif m and m.group(1) == fence and not m.group(2):
            key = "python" if lang in ("python", "py", "python3") else lang
            blocks.setdefault(key, []).append("\n".join(lines))
            lang = None
        else:
            lines.append(line)
    found = blocks["python"] or blocks[""]
    if not found:
        raise ValueError("Model response contained no ```python code block")
    return max(found, key=len).strip() + "\n"
