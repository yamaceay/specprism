"""
testing.py  -  Helpers for testing a reader: files in memory, extraction, tree comparison.

.. code-block:: python

    from specprism.testing import assert_tree, extract

    def test_dotenv() -> None:
        node = extract(DotEnv(), {".env.example": "PORT=8080\\n"}, path=".env.example", namespace="env")
        assert_tree(node, '''
            kind: dotenv.namespace
            children:
              vars:
                kind: dotenv.group
                children:
                  PORT: {kind: dotenv.var, attrs: {default: "8080"}}
        ''')

``extract`` takes an extractor or the name of an installed one, the files of
the revision as ``{path: text}``, and the source's keys.  ``assert_tree``
compares a node with the YAML ``specprism extract`` would write for it, and
shows a diff when they differ.
"""

from __future__ import annotations

import difflib
import textwrap
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .core.config import Source
from .core.ir import Node
from .core.serialize import dump_obj, node_from_dict, node_to_dict
from .extractors import Extractor, get


@dataclass(frozen=True)
class MemFiles:
    """The files of one revision, in memory (``specprism.core.gitio.Files``)."""

    files: dict[str, str] = field(default_factory=dict)
    label: str = "<memory>"

    def read(self, path: str) -> str:
        if path not in self.files:
            raise FileNotFoundError(f"{self.label}:{path}: no such file")
        return self.files[path]

    def paths(self) -> list[str]:
        return sorted(self.files)


def extract(extractor: Extractor | str, files: dict[str, str], *, namespace: str = "code",
            root: Path = Path(), **source: Any) -> Node:
    """Run *extractor* on *files* as the source ``{namespace, **source}`` would."""
    x = get(extractor) if isinstance(extractor, str) else extractor
    return x.extract(Source(namespace=namespace, extractor=x.id, **source), MemFiles(files), root)


def assert_tree(node: Node, expected: str, *, with_source: bool = False) -> None:
    """Fail, with a diff, unless *node* is the tree *expected* (YAML, as ``extract`` writes a node)."""
    want = node_to_dict(node_from_dict(node.name, yaml.safe_load(textwrap.dedent(expected))), with_source=with_source)
    got = node_to_dict(node, with_source=with_source)
    if got != want:
        lines = difflib.unified_diff(dump_obj(want).splitlines(), dump_obj(got).splitlines(),
                                     "expected", "extracted", lineterm="")
        raise AssertionError("trees differ:\n" + "\n".join(lines))
