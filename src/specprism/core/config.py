"""
config.py  -  Project configuration (``specprism.yaml``).

.. code-block:: yaml

    version: 1
    sources:
      - namespace: api
        extractor: openapi
        path: openapi.yaml
        profile: standard          # any other key is an option of the extractor
    diff: {profile: standard}      # see compare.py
    knowhow: knowhow/              # a file, or a directory of *.knowhow.yaml
    policy: policy.yaml

Paths are relative to the directory holding the file.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, PrivateAttr, model_validator

from .compare import DiffConfig
from .selector import Selector

FILENAME = "specprism.yaml"

_API = """\
# specprism project: what to extract, how to compare it, what is known about it.
version: 1
sources:
  - namespace: api
    extractor: openapi
    path: openapi.yaml
"""
_CODE = """\
  # - namespace: code
  #   extractor: pyrules
  #   include: ["src/**/*.py"]
  #   rules: [preset:pydantic]
"""
_DIFF = """\
diff:
  profile: standard
"""
_RENAMES = """\
  rules:
    # Refactors rename code often: pair a removed and an added look-alike as
    # one rename below code:.  Remove the rule to report them separately.
    - match: "code:**"
      renames: {enabled: true, threshold: 0.8}
"""
_HINTS = """\
# knowhow: knowhow/          # a file, or a directory of *.knowhow.yaml
# policy: policy.yaml
"""

TEMPLATE = _API + _CODE + _DIFF + _RENAMES + _HINTS
SPEC_ONLY_TEMPLATE = _API + _DIFF + _HINTS


class Source(BaseModel):
    model_config = ConfigDict(extra="allow")

    namespace: str
    extractor: str
    path: str | None = None
    include: list[str] = []
    exclude: list[str] = []

    @model_validator(mode="after")
    def _check(self) -> Source:
        Selector(self.namespace)                     # validates the identifier
        return self

    @property
    def options(self) -> dict[str, Any]:
        return dict(self.model_extra or {})


class Project(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal[1] = 1
    sources: list[Source]
    diff: DiffConfig = DiffConfig()
    knowhow: str | None = None
    policy: str | None = None
    _root: Path = PrivateAttr(default_factory=Path.cwd)

    @model_validator(mode="after")
    def _check(self) -> Project:
        names = [s.namespace for s in self.sources]
        if dupes := sorted({n for n in names if names.count(n) > 1}):
            raise ValueError(f"duplicate source namespaces: {dupes}")
        return self

    @classmethod
    def load(cls, path: str | Path) -> Project:
        path = Path(path)
        project = cls.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
        project._root = path.resolve().parent
        return project

    @property
    def root(self) -> Path:
        return self._root

    def path(self, rel: str | None) -> Path | None:
        return None if rel is None else self._root / rel
