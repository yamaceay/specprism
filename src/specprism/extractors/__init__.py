"""
specprism.extractors  -  source -> IR plugins.

An extractor turns one configured :class:`~specprism.core.config.Source` into
its namespace node.  Extractors are found through the ``specprism.extractors``
entry-point group, so third-party packages can ship their own::

    [project.entry-points."specprism.extractors"]
    openapi = "specprism.extractors.openapi:OpenAPI"
"""

from __future__ import annotations

import hashlib
import json
from importlib.metadata import entry_points
from pathlib import Path
from typing import Protocol

from ..core.config import Project, Source
from ..core.gitio import Files
from ..core.ir import Document, Node

GROUP = "specprism.extractors"


class Extractor(Protocol):
    """Turn one source into its namespace node.

    *files* reads sources at the revision being extracted; *root* is the
    project directory in the working tree, for configuration such as rule
    files, so both sides of a diff are extracted with the same rules.
    """

    id: str

    def extract(self, source: Source, files: Files, root: Path) -> Node: ...


def get(name: str) -> Extractor:
    found = {ep.name: ep for ep in entry_points(group=GROUP)}
    if name not in found:
        raise ValueError(f"unknown extractor {name!r} (installed: {', '.join(sorted(found))})")
    return found[name].load()()


def fingerprint(project: Project) -> str:
    """A hash of the extraction settings (the sources), stored with a baseline."""
    data = json.dumps([s.model_dump(mode="json") for s in project.sources], sort_keys=True)
    return hashlib.sha256(data.encode()).hexdigest()[:16]


def build(project: Project, files: Files) -> Document:
    """Extract every source of *project* from *files* into one document."""
    extractors = [(s, get(s.extractor)) for s in project.sources]
    return Document.new(
        *(x.extract(s, files, project.root) for s, x in extractors),
        producer=",".join(f"{x.id}@1" for _, x in extractors),
        inputs=[p for s, _ in extractors for p in ([s.path] if s.path else s.include)],
    )
