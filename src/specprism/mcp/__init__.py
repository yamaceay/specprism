"""
specprism.mcp  -  ``specprism mcp``: a local, read-only MCP server (``uv tool install 'specprism[mcp]'``).

Any AI client (Claude Code, Claude Desktop, Cursor, ...) brings its own model
and uses specprism's deterministic operations as tools (:mod:`.tools`),
learns the file formats from resources and the workflows from prompts
(:mod:`.prompts`).  The core never imports this package: the command is
added through the ``specprism.cli`` entry point, and only when the ``mcp``
extra is installed (``specprism mcp`` says how to install it otherwise).
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import mcp  # noqa: F401  (the extra: without it this command is not offered)
import typer

app = typer.Typer(help="Run the MCP server (stdio, read-only, local).")


@app.callback(invoke_without_command=True)
def run(root: Annotated[Path, typer.Option("--root", help="Project root: paths resolve inside it",
                                           exists=True, file_okay=False)] = Path()) -> None:
    """Serve specprism's tools, schemas and prompts to an AI client over stdio."""
    from .server import serve

    serve(root)
