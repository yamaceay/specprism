"""
starter.py  -  The files ``specprism init`` writes.

Without options: a commented ``specprism.yaml`` (:data:`core.config.TEMPLATE`).

``--fastapi module:attr`` sets up a FastAPI app, whose spec is its own export:

- ``scripts/export_openapi.py`` writes ``build/openapi.json`` from
  ``app.openapi()``; ``check --export`` runs it (see :mod:`specprism.service`).
- ``specprism.yaml`` reads that export as ``api``.  With ``--spec PATH`` (a
  committed spec), ``api`` is the committed spec, the export is ``impl``, and
  ``knowhow/drift.knowhow.yaml`` says the two must agree: the same endpoints,
  parameters, status codes and schemas, with the same constraints.
"""

from __future__ import annotations

import re

from .core.config import FILENAME, TEMPLATE

SCRIPT = "scripts/export_openapi.py"
EXPORT = "build/openapi.json"
DRIFT = "knowhow/drift.knowhow.yaml"

_SCRIPT = '''\
"""Write {export}: the OpenAPI document of the FastAPI app {app}.

specprism reads it as a source. `specprism check --export "python {script}"`
runs it in the working tree and in a checkout of --base. Written by
`specprism init --fastapi {app}`: edit the import if the app is built
differently.
"""

import json
import sys
from pathlib import Path

root = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(root), str(root / "src")]   # the app, installed or not
from {module} import {attr} as app  # noqa: E402

out = root / "{export}"
out.parent.mkdir(exist_ok=True)
out.write_text(json.dumps(app.openapi(), indent=1, sort_keys=True) + "\\n")
'''

_HEADER = '''\
# specprism project for the FastAPI app {app}, written by
# `specprism init --fastapi`. {export} is the app's own OpenAPI export
# ({script}); keep build/ out of git. Check a branch with
#   specprism check --base main --export "python {script}"
'''

_ALONE = '''\
version: 1
sources:
  - namespace: api                # the spec, as the code produces it
    extractor: openapi
    path: {export}
'''

_PAIRED = '''\
# Without --base, it reports only where {spec} and the code disagree.
version: 1
sources:
  - namespace: api                # the committed spec
    extractor: openapi
    path: {spec}
  - namespace: impl               # the spec, as the code produces it
    extractor: openapi
    path: {export}
knowhow: knowhow/
'''

_DRIFT = '''\
# The committed spec (api) and the app's export (impl) must agree. Each
# entry lists what is compared; drop a line to stop comparing it, or add
# known_change entries for differences that are intended.
version: 3
entries:
  - id: fastapi-endpoints
    kind: equivalence
    a: "api:endpoints/{op}"
    b: "impl:endpoints/{op}"
    require: [a, b]                 # an endpoint, parameter or status code on one side only
    map:
      parameters/path: parameters/path
      parameters/query: parameters/query
      parameters/header: parameters/header
      parameters/cookie: parameters/cookie
      responses: responses
    compare: [required, deprecated]
  - id: fastapi-schemas
    kind: equivalence
    a: "api:schemas/{model}"
    b: "impl:schemas/{model}"
    require: [a, b]                 # a schema or property on one side only
    map: {properties: properties}
    compare: [type, format, required, enum, default, minimum, maximum, exclusiveMinimum,
              exclusiveMaximum, minLength, maxLength, pattern, minItems, maxItems]
'''


def files(fastapi: str | None = None, spec: str | None = None) -> dict[str, str]:
    """Path -> content of the files to write."""
    if fastapi is None:
        if spec is not None:
            raise ValueError("--spec needs --fastapi")
        return {FILENAME: TEMPLATE}
    if not (m := re.fullmatch(r"([A-Za-z_][\w.]*):([A-Za-z_]\w*)", fastapi)):
        raise ValueError(f"--fastapi {fastapi!r}: expected module:attribute, e.g. app.main:app")
    names = {"app": fastapi, "module": m[1], "attr": m[2], "script": SCRIPT, "export": EXPORT, "spec": spec}
    config = _HEADER.format(**names) + (_PAIRED if spec else _ALONE).format(**names)
    out = {FILENAME: config, SCRIPT: _SCRIPT.format(**names)}
    return out | ({DRIFT: _DRIFT} if spec else {})
