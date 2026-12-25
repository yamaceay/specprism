"""
server.py  -  The specprism MCP server: tools, resources and prompts, over stdio.

:func:`create` builds the server for a project root; :func:`serve` runs it
in that root.  The server is local and read-only: it reads files under the
root and the git repository there, never writes, and makes no network calls.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from importlib.metadata import version
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ResourceNotFoundError
from mcp_types import ToolAnnotations

from ..core import selector, vocabulary
from ..core.config import FILENAME, Project
from ..core.knowhow import Knowhow
from ..core.policy import Policy
from ..core.serialize import IR_SCHEMA, dump_obj
from ..extractors.pyrules.model import RuleFile
from . import prompts
from .tools import TOOLS, Tools

READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)

INSTRUCTIONS = """\
specprism diffs API specs and code as one tree of nodes addressed by selectors
(`namespace:seg/seg`), explains changes with know-how entries, and judges them
with a policy. Start with `check` (unexplained changes between two git
revisions or spec files); inspect nodes with `show` and `list_nodes`. Before
saving a know-how entry, run `validate_knowhow`; before saving a pyrules rule,
run `test_rules` and `lint_rules`. Every tool is read-only: save files with
your own tools, after the user agrees. Formats: specprism://schema/knowhow,
specprism://schema/rules, specprism://schema/policy, specprism://schema/ir, specprism://docs/selectors,
specprism://docs/vocabulary.
"""


def create(root: Path) -> MCPServer:
    """The server for the project at *root*."""
    server = MCPServer("specprism", version=version("specprism"), instructions=INSTRUCTIONS)
    tools = Tools(root)
    for name in TOOLS:
        server.add_tool(getattr(tools, name), annotations=READ_ONLY, structured_output=True)

    texts = {f"schema/{name}": ("application/schema+json", f"JSON Schema of a {name} file",
                                json.dumps(model.model_json_schema(), indent=1))
             for name, model in (("knowhow", Knowhow), ("rules", RuleFile), ("policy", Policy))}
    texts["schema/ir"] = ("application/schema+json", "JSON Schema of a tree file (the ir source; extract's output)",
                          json.dumps(IR_SCHEMA, indent=1))
    texts["docs/selectors"] = ("text/markdown", "Selector and pattern syntax, with escaping", selector.__doc__ or "")
    texts["docs/vocabulary"] = ("text/markdown", "The attr names readers share, and what an absent attr means",
                                vocabulary.__doc__ or "")
    for path, (mime, description, text) in texts.items():
        server.resource(f"specprism://{path}", name=path.replace("/", "-"), mime_type=mime,
                        description=description)(_constant(text))

    @server.resource("specprism://project", name="project", mime_type="application/yaml",
                     description=f"The project's {FILENAME}, with defaults filled in")
    def project() -> str:
        path = root / FILENAME
        if not path.is_file():
            raise ResourceNotFoundError(f"no {FILENAME} in the project root")
        return dump_obj(Project.load(path).model_dump(mode="json", by_alias=True, exclude_none=True))

    server.prompt(description="Draft know-how entries for the unexplained changes, from the texts that "
                              "explain them, and validate them")(prompts.explain_changes)
    server.prompt(description="Write a pyrules rule from an example definition and test it")(prompts.write_rule)
    server.prompt(description="Summarise check findings for a reviewer")(prompts.review_pr)
    return server


def _constant(text: str) -> Callable[[], str]:
    return lambda: text


def serve(root: Path) -> None:
    """Run the server for *root* over stdio."""
    create(root).run("stdio")
