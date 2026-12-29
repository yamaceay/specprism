"""
gitio.py  -  Read project files from the working tree, a directory or a git revision.

A revision is read with ``git show <rev>:./<path>`` and listed with ``git
ls-tree`` (no checkout), so ``--base origin/main`` works in a dirty tree and in
CI.  Revisions are always passed after ``--end-of-options``, so a value such as
``--output=x`` is never read as an option.

:func:`classify` decides what a ``--base`` / ``--head`` value names.  A path
that is also a git revision is an error rather than a silent choice: write
``./name`` for the path or ``name^{commit}`` for the revision.

Paths are POSIX and relative to the project root (the directory holding
``specprism.yaml``).  A directory is listed without its hidden directories
and ``__pycache__``.

:func:`checkout` makes a temporary ``git worktree`` of a revision, for
commands that must run in its files (``--export``); it is removed afterwards.

Globs (:func:`select`): ``*`` and ``?`` stay within one path segment, ``**``
spans any number of segments (``src/**/*.py`` matches ``src/a.py``).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Literal, Protocol

Ref = Literal["worktree", "directory", "file", "revision"]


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
        return self._git("show", "--end-of-options", f"{self.rev}:./{path}", what=path)

    def paths(self) -> list[str]:
        return sorted(self._git("ls-tree", "-r", "--name-only", "--end-of-options", self.rev,
                                what=".").splitlines())

    def _git(self, *args: str, what: str) -> str:
        run = subprocess.run(["git", "-C", str(self.root), *args], capture_output=True, encoding="utf-8")
        if run.returncode:
            raise FileNotFoundError(f"{self.rev}:{what}: {run.stderr.strip()}")
        return run.stdout


def classify(root: Path, ref: str | None) -> Ref:
    """What *ref* names: the working tree (None), a directory, a file (a stored baseline) or a git
    revision of the repository at *root*."""
    if ref is None:
        return "worktree"
    path = Path(ref)
    kind: Ref = "directory" if path.is_dir() else "file" if path.is_file() else "revision"
    if kind != "revision" and is_revision(root, ref):
        raise ValueError(f"{ref!r} is both a {kind} and a git revision: "
                         f"write './{ref}' for the {kind} or '{ref}^{{commit}}' for the revision")
    return kind


def is_revision(root: Path, ref: str) -> bool:
    run = subprocess.run(["git", "-C", str(root), "rev-parse", "--verify", "--quiet", "--end-of-options",
                          f"{ref}^{{commit}}"], capture_output=True)
    return run.returncode == 0


@contextmanager
def checkout(root: Path, ref: str) -> Iterator[Path]:
    """*root* as it is at revision *ref*, in a temporary worktree that is removed afterwards."""
    def git(*args: str) -> str:
        run = subprocess.run(["git", "-C", str(root), *args], capture_output=True, encoding="utf-8")
        if run.returncode:
            raise ValueError(f"{ref}: {run.stderr.strip()}")
        return run.stdout.strip()

    sha = git("rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}")
    top = Path(git("rev-parse", "--show-toplevel")).resolve()
    tmp = Path(tempfile.mkdtemp(prefix="specprism-"))
    git("worktree", "add", "--detach", "--quiet", str(tmp), sha)
    try:
        yield tmp / root.resolve().relative_to(top)
    finally:
        subprocess.run(["git", "-C", str(root), "worktree", "remove", "--force", str(tmp)], capture_output=True)
        shutil.rmtree(tmp, ignore_errors=True)


def files_at(root: Path, ref: str | None) -> Files:
    """The working tree (``ref`` None), a directory, or a git revision."""
    kind = classify(root, ref)
    if kind == "file":
        raise ValueError(f"{ref!r} is a file, not a directory or a git revision")
    return DirFiles(root) if ref is None else DirFiles(Path(ref)) if kind == "directory" else GitFiles(root, ref)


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
