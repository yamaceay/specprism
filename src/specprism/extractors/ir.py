"""
ir.py  -  Bring your own reader: a tree file written by any script, in any language.

When neither a standard export (OpenAPI, JSON Schema) nor rules (pyrules)
describe a codebase, a project writes the tree itself.  It costs what the
codebase's quirks cost, not more: a script emits only the nodes and attrs it
wants compared.

.. code-block:: yaml

    - namespace: code
      extractor: ir
      path: build/code.ir.yaml            # written by the project's own script

The file is what ``specprism extract`` writes: a ``$specprism`` header with
the format version, then one namespace (renamed to the source's)::

    $specprism: {ir: 1}
    code:
      kind: my.namespace
      children:
        models:
          kind: my.group
          children:
            Payment:
              kind: my.class
              attrs: {additionalProperties: false}
              source: app/models.py:12
              children: ...

Node names are unique among siblings; attrs are scalars or lists of scalars
and use the shared vocabulary (see vocabulary.py) where they describe data;
``@`` names are reserved for derived attrs.  The format's JSON Schema is
:data:`~..core.serialize.IR_SCHEMA` (MCP: ``specprism://schema/ir``).

Versions: the header names the format version.  specprism reads every
version it has published, at least until 1.0, and a file of a version it
does not know is refused with the versions it reads.

A file generated in CI exists only in the working tree: use it for drift
(``specprism check`` without ``--base``), or commit it like a lockfile to
compare it across revisions.
"""

from __future__ import annotations

from pathlib import Path

import yaml

from ..core.config import Source
from ..core.gitio import Files
from ..core.ir import Node
from ..core.serialize import IR_VERSIONS, read


class IR:
    """Plugin entry point: ``path`` is the tree file; there are no other source keys."""

    id = "ir"

    def extract(self, source: Source, files: Files, root: Path) -> Node:
        if not source.path:
            raise ValueError(f"source {source.namespace!r}: the ir extractor needs 'path'")
        if source.options:
            raise ValueError(f"source {source.namespace!r}: the ir extractor takes no {sorted(source.options)}")
        path = source.path
        try:
            doc, header = read(files.read(path))
        except (ValueError, yaml.YAMLError) as e:
            raise ValueError(f"{path}: {e}") from None
        version = header.get("ir")
        if version not in IR_VERSIONS:
            supported = ", ".join(map(str, IR_VERSIONS))
            found = "has no format version" if version is None else f"is format version {version!r}"
            raise ValueError(f"{path} {found}; this specprism reads $specprism: {{ir: N}} for N in {supported}")
        namespaces = list(doc.root.children.values())
        if len(namespaces) != 1:
            raise ValueError(f"{path}: expected one namespace, found {len(namespaces)}")
        return namespaces[0].model_copy(update={"name": source.namespace})
