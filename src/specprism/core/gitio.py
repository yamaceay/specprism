"""
gitio.py  -  Read project files from the working tree, a directory or a git revision.

A revision is read with ``git show <rev>:./<path>`` and listed with ``git
ls-tree`` (no checkout), so ``--base origin/main`` works in a dirty tree and in
CI.  Paths are POSIX and relative to the project root (the directory holding
``specprism.yaml``).  A directory is listed without its hidden directories
and ``__pycache__``.

Globs (:func:`select`): ``*`` and ``?`` stay within one path segment, ``**``
spans any number of segments (``src/**/*.py`` matches ``src/a.py``).
"""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Protocol


class Files(Protocol):
    label: str

    def read(self, path: str) -> str: ...

    def paths(self) -> list[str]: ...


@dataclass(frozen=True)
class DirFiles:
    root: Path

    @property
    def label(self) -> str:
        return str(self.root)

    def read(self, path: str) -> str:
        return (self.root / path).read_text(encoding="utf-8")

    def paths(self) -> list[str]:
        found = []
        for top, dirs, names in os.walk(self.root):
            dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d != "__pycache__")
            rel = Path(top).relative_to(self.root)
            found += [(rel / n).as_posix() for n in names]
        return sorted(found)


@dataclass(frozen=True)
class GitFiles:
    root: Path
    rev: str

    @property
    def label(self) -> str:
        return self.rev

    def read(self, path: str) -> str:
        return self._git("show", f"{self.rev}:./{path}", what=path)

    def paths(self) -> list[str]:
        return sorted(self._git("ls-tree", "-r", "--name-only", self.rev, what=".").splitlines())

    def _git(self, *args: str, what: str) -> str:
        run = subprocess.run(["git", "-C", str(self.root), *args], capture_output=True, encoding="utf-8")
        if run.returncode:
            raise FileNotFoundError(f"{self.rev}:{what}: {run.stderr.strip()}")
        return run.stdout


def files_at(root: Path, ref: str | None) -> Files:
    """The working tree (``ref`` None), a directory, or a git revision."""
    if ref is None:
        return DirFiles(root)
    return DirFiles(Path(ref)) if Path(ref).is_dir() else GitFiles(root, ref)


@cache
def _glob(pattern: str) -> re.Pattern[str]:
    out = []
    for part in re.split(r"(\*\*/|\*\*|\*|\?)", pattern):
        out.append({"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*", "?": "[^/]"}.get(part, re.escape(part)))
    return re.compile("".join(out))


def select(paths: Iterable[str], include: Iterable[str], exclude: Iterable[str] = ()) -> list[str]:
    """*paths* matching any *include* glob and no *exclude* glob, sorted."""
    inc, exc = [_glob(p) for p in include], [_glob(p) for p in exclude]
    return sorted(p for p in paths
                  if any(g.fullmatch(p) for g in inc) and not any(g.fullmatch(p) for g in exc))
