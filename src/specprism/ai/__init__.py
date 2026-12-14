"""
specprism.ai  -  Experimental: write-time drafting with a language model (``pip install 'specprism[ai]'``).

The model writes YAML, the static toolchain decides whether it is kept:
every drafted entry or rule is validated, checked against the facts it cites
and linted before it is written, and nothing is used until a person reviews
and commits it.  The core never imports this package: its commands are the
``specprism ai`` group (:mod:`.cli`), added through the ``specprism.cli``
entry point only when the extra is installed.

A provider has one method, ``complete(system, user, json_schema) -> str``,
returning JSON that should match *json_schema* (it is validated again here).
Providers are found through the ``specprism.providers`` entry-point group::

    [project.entry-points."specprism.providers"]
    anthropic = "specprism.ai.anthropic:Anthropic"
"""

from __future__ import annotations

import json
from importlib.metadata import entry_points
from typing import Any, Protocol

GROUP = "specprism.providers"


class Provider(Protocol):
    model: str                    # recorded in provenance

    def complete(self, system: str, user: str, json_schema: dict[str, Any]) -> str: ...


def get(name: str, model: str | None = None) -> Provider:
    found = {ep.name: ep for ep in entry_points(group=GROUP)}
    if name not in found:
        raise ValueError(f"unknown provider {name!r} (installed: {', '.join(sorted(found)) or 'none'})")
    cls = found[name].load()
    return cls(model) if model else cls()


def ask(provider: Provider, system: str, user: str, schema: dict[str, Any]) -> dict[str, Any]:
    """The provider's answer as a mapping; an answer that is not a JSON object is an error."""
    text = provider.complete(system, user, schema)
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise ValueError(f"the model's answer is not JSON: {e}") from None
    if not isinstance(data, dict):
        raise ValueError("the model's answer is not a JSON object")
    return data


def strict(properties: dict[str, Any]) -> dict[str, Any]:
    """An object schema in the form structured outputs accept: closed, every key required."""
    return {"type": "object", "additionalProperties": False,
            "required": list(properties), "properties": properties}
