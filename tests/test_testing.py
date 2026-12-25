"""
test_testing.py  -  The reader test kit, on the example extractor from the architecture docs.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from specprism.core.config import Source
from specprism.core.gitio import Files
from specprism.core.ir import Node, SourceRef
from specprism.testing import MemFiles, assert_tree, extract


class DotEnv:
    """`.env.example` -> one node per variable, its default as an attr (as in docs/architecture.md)."""

    id = "dotenv"

    def extract(self, source: Source, files: Files, root: Path) -> Node:
        ns = Node(kind="dotenv.namespace", name=source.namespace)
        group = ns.add(Node(kind="dotenv.group", name="vars"))
        for i, line in enumerate(files.read(source.path).splitlines(), start=1):
            key, sep, value = line.partition("=")
            if sep and not key.lstrip().startswith("#"):
                group.add(Node(kind="dotenv.var", name=key.strip(), attrs={"default": value.strip()},
                               source=SourceRef(file=source.path, line=i)))
        return ns


TREE = """
    kind: dotenv.namespace
    children:
      vars:
        kind: dotenv.group
        children:
          PORT: {kind: dotenv.var, attrs: {default: "8080"}, source: .env.example:2}
"""


def test_extract_and_assert_tree() -> None:
    node = extract(DotEnv(), {".env.example": "# web\nPORT=8080\n"}, path=".env.example", namespace="env")
    assert_tree(node, TREE, with_source=True)
    with pytest.raises(AssertionError, match=r'(?s)trees differ.*-.*default: .8080.*\+.*default: .80.'):
        assert_tree(extract(DotEnv(), {".env.example": "PORT=80\n"}, path=".env.example"), TREE)


def test_extract_by_name_with_source_keys() -> None:
    spec = "openapi: 3.1.0\ninfo: {title: t, version: '1'}\npaths: {}\ncomponents:\n  schemas:\n    A: {const: x}\n"
    node = extract("openapi", {"s.yaml": spec}, namespace="api", path="s.yaml", profile="strict")
    assert node.children["schemas"].children["A"].attrs == {"const": "x"}


def test_mem_files() -> None:
    files = MemFiles({"b": "2", "a": "1"})
    assert (files.paths(), files.read("a")) == (["a", "b"], "1")
    with pytest.raises(FileNotFoundError):
        files.read("c")
