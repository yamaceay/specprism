"""
anthropic.py  -  The Anthropic provider (Claude, structured outputs).

Credentials come from the environment as the ``anthropic`` SDK resolves them
(``ANTHROPIC_API_KEY``, or a profile from ``ant auth login``).  The answer is
constrained to the given JSON schema; refusals and truncated answers are
errors.  A request the model declines is retried on a fallback model chosen
by the API (``fallbacks: default``).
"""

from __future__ import annotations

from typing import Any

import anthropic

DEFAULT_MODEL = "claude-opus-5-5"


class Anthropic:
    def __init__(self, model: str = DEFAULT_MODEL, effort: str = "high") -> None:
        self.model, self.effort = model, effort
        self._client = anthropic.Anthropic()

    def complete(self, system: str, user: str, json_schema: dict[str, Any]) -> str:
        with self._client.beta.messages.stream(
            model=self.model,
            max_tokens=64000,
            system=system,
            messages=[{"role": "user", "content": user}],
            output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": json_schema}},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        ) as stream:
            message = stream.get_final_message()
        if message.stop_reason == "refusal":
            raise ValueError("the model declined the request")
        if message.stop_reason == "max_tokens":
            raise ValueError("the model's answer was cut off (too many changes or texts at once?)")
        return next(b.text for b in message.content if b.type == "text")
