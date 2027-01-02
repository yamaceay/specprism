"""
service.py  -  specprism's operations as a typed API: what the CLI and the MCP server call.

Inputs are the CLI's: spec files (an implicit project with one OpenAPI source
in namespace ``api``), or a project file (default ``./specprism.yaml``) plus
revisions.  A revision is a git revision, a directory or a stored baseline
(the output of ``extract``); ``None`` is the working tree.  In a comparison,
either spec can name a file at a git revision with ``REV:PATH``.  Relative
paths are relative to the current directory.

``export`` (``--export``) is a shell command that writes generated sources,
such as a FastAPI app's OpenAPI document.  It runs in the project directory
of the working tree and, for a git revision, of a temporary checkout of it,
which is then read as a directory.  A base revision without the project
file predates the setup, so nothing there can be exported: the change that
adds the setup is checked for drift only, with a warning (ADR 0011).
Likewise a source whose file is in the head but not at the base is read from
where the base had its namespace (a renamed spec) or, if the base had none,
is new in this change: all of it is added, with a warning (ADR 0017).  It
runs only when a caller passes it: never from a project file, and never
from the MCP server.  It runs in the
caller's environment: ``uvx`` puts specprism's own throwaway environment
first on ``PATH``, so that entry is dropped (:func:`export_env`), and
``python`` in the command is the project's.

The functions return values and raise one of :data:`ERRORS` for bad input,
with a message meant for people (:func:`message`).  They never print or exit;
warnings go through :mod:`warnings`.  ``check`` is :func:`evaluate` with
``check=True``.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import sysconfig
import warnings
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeGuard

import yaml

from .core.compare import DiffRule, RenameSettings
from .core.config import FILENAME, Project, Source
from .core.diff import Change
from .core.diff import diff as structural_diff
from .core.gitio import Files, GitFiles, checkout, classify, files_at, is_revision
from .core.ir import Document, Node
from .core.knowhow import Issue, Knowhow, KnownChange, drift, entry_ids, lint, stale
from .core.policy import Policy, Verdict, judge
from .core.serialize import IR_VERSION, read
from .extractors import build, fingerprint
from .extractors.pyrules import Hit, corpus, hits
from .extractors.pyrules.model import RuleFile
from .extractors.pyrules.model import lint as rules_lint_warnings

ERRORS = (ValueError, OSError, SyntaxError, yaml.YAMLError)


def _shown(name: str) -> str:
    """*name* relative to the working directory when it is inside it: paths are resolved before opening."""
    try:
        return Path(name).resolve().relative_to(Path.cwd().resolve()).as_posix()
    except ValueError:
        return str(name)


def message(e: Exception) -> str:
    """The error text without pydantic's documentation links, or Python's errno prefix."""
    if isinstance(e, FileNotFoundError) and e.filename:
        return f"no such file: {_shown(e.filename)}"
    if isinstance(e, IsADirectoryError) and e.filename:
        return f"is a directory, not a file: {_shown(e.filename)}"
    return "\n".join(line for line in str(e).splitlines()
                     if not line.strip().startswith("For further information"))


@dataclass(frozen=True)
class Tuning:
    """Command-line switches, layered on the project as extra rules (last rule wins)."""

    ignore_attr: tuple[str, ...] = ()
    expand_refs: bool = False
    flatten_allof: bool = False
    detect_renames: bool = False

    def apply(self, project: Project) -> Project:
        canon = {k: True for k in ("expand_refs", "flatten_allof") if getattr(self, k)}
        sources = [
            Source(**{**s.model_dump(), "rules": [*s.options.get("rules", []), {"match": "**", **canon}]})
            if canon and s.extractor == "openapi" else s
            for s in project.sources
        ]
        diff = project.diff.ignoring(*self.ignore_attr)
        if self.detect_renames:
            diff = diff.with_rules(DiffRule(match="**", renames=RenameSettings()))
        return project.model_copy(update={"sources": sources, "diff": diff})


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------

SPEC_NAMES = ("openapi.yaml", "openapi.yml", "openapi.json", "swagger.yaml", "swagger.yml", "swagger.json")


def project(config: Path | None, *, required: bool) -> Project | None:
    path = config or Path(FILENAME)
    if config or path.exists():
        return Project.load(path)
    if required:
        return detected()
    return None


def detected() -> Project:
    """The project of a directory with no project file but one spec in it (openapi.yaml, ...).

    A standard setup needs no configuration: the spec is read as ``api``, and
    ``knowhow/``, if there is one, is the know-how.
    """
    found = [name for name in SPEC_NAMES if Path(name).is_file()]
    if len(found) != 1:
        also = f" (found {' and '.join(found)})" if found else ""
        raise ValueError(f"no {FILENAME} here{also}: pass spec files, run 'specprism init', or --config")
    knowhow = "knowhow/" if Path("knowhow").is_dir() else None
    warnings.warn(f"no {FILENAME}: reading {found[0]} as the spec"
                  + (" and knowhow/ as know-how" if knowhow else "")
                  + "; 'specprism init' writes a project file to change that", stacklevel=2)
    return Project(sources=[Source(namespace="api", extractor="openapi", path=found[0])], knowhow=knowhow)


def implicit(spec: Path | str) -> Project:
    """The project behind a bare spec file: one OpenAPI source in namespace ``api``."""
    return Project(sources=[Source(namespace="api", extractor="openapi", path=str(spec))])


def _baseline(project: Project, path: Path) -> tuple[Document, dict[str, Any]]:
    doc, header = read(path.read_text(encoding="utf-8"))
    if (fp := header.get("fingerprint")) is None:
        warnings.warn(f"{path} has no fingerprint: cannot tell whether it matches the source settings",
                      stacklevel=2)
    elif fp != fingerprint(project):
        raise ValueError(f"{path} was extracted with other source settings: re-extract it with "
                         f"'specprism extract -o {path}' (and the same switches)")
    return doc, header


def load(project: Project, rev: str | None) -> Document:
    """The document of *project* at *rev*."""
    if _is_baseline(project, rev):
        return _baseline(project, Path(rev))[0]
    return build(project, files_at(project.root, rev))


def _is_baseline(project: Project, rev: str | None) -> TypeGuard[str]:
    return classify(project.root, rev) == "file"


def single(spec: Path | None, config: Path | None, rev: str | None, tuning: Tuning = Tuning()) -> Project:
    """The project for one revision: a spec file's, or the project file's."""
    if spec and rev:
        raise ValueError("--rev needs a project, not a spec file")
    found = implicit(spec) if spec else project(config, required=True)
    assert found is not None
    return tuning.apply(found)


@dataclass(frozen=True)
class Pair:
    a: Document
    b: Document
    labels: tuple[str, str]
    project: Project                     # whose settings apply


def _read_spec(spec: Path, tuning: Tuning) -> tuple[Document, str, Project]:
    """A spec argument, its report label and its implicit project. Literal files take precedence."""
    name = spec.as_posix()
    rev, _, path = name.partition(":")
    if rev and path and not re.match(r"[A-Za-z]:[\\/]", name) and not spec.is_file():
        project = tuning.apply(implicit(path))
        return build(project, GitFiles(project.root, rev)), name, project
    project = tuning.apply(implicit(spec))
    return load(project, None), str(spec), project


def pair(specs: list[Path] | None, base: str | None, head: str | None, config: Path | None,
         tuning: Tuning = Tuning(), *, single: bool = False, export: str | None = None) -> Pair:
    """A and B, their labels, and the project whose settings apply.

    With *single*, one spec file or a missing ``base`` gives A = B.  *export* runs first (see above).
    """
    if specs:
        if len(specs) not in ((1, 2) if single else (2,)) or base or head or export:
            raise ValueError(f"pass {'one or ' * single}two spec files, or --base/--head (and --export) "
                             "with a project")
        sides = [_read_spec(s, tuning) for s in specs]
        a, label_a, _ = sides[0]
        b, label_b, settings = sides[-1]
        return Pair(a, b, (label_a, label_b), settings)
    found = project(config, required=True)
    assert found is not None
    if base is None and not single:
        raise ValueError("--base is required with a project")
    file = config or Path(FILENAME)
    if export and base is not None and file.is_file() and not _set_up_at(file, base):
        warnings.warn(f"{base} has no {file.name} yet: checking drift only; breaking changes are checked "
                      "once this setup is merged", stacklevel=2)
        base = None
    found = tuning.apply(found)
    label = head or "working tree"
    outputs = [s.path for s in found.sources if s.path]
    with _exported(found.root, export, outputs, head, *([base] if base is not None else [])) as (h, *bs):
        b = load(found, h)
        a = load(_at_base(found, file.name, bs[0], h, base or ""), bs[0]) if bs else b
        return Pair(a, b, (base or label, label), found)


def _at_base(found: Project, name: str, rev: str | None, head: str | None, label: str) -> Project:
    """*found* as the base *rev* reads it: a source whose file is at *head* but not at *rev* is read from
    where the base had its namespace (a renamed spec), or left out if the base had none (it is new)."""
    if rev is None or _is_baseline(found, rev) or (classify(found.root, rev) == "revision"
                                                   and not is_revision(found.root, rev)):
        return found                                  # an unknown revision fails where it is read
    there, here = files_at(found.root, rev), files_at(found.root, head)
    was = _paths_at(there, name, f"{label}:{name}")
    sources = []
    for s in found.sources:
        if not s.path or _has(there, s.path) or not _has(here, s.path):
            sources.append(s)                          # a path missing on both sides fails where it is read
        elif (old := was.get(s.namespace)) and _has(there, old):
            warnings.warn(f"{s.path} is not at {label}: comparing it with {old}, {s.namespace}'s spec there",
                          stacklevel=3)
            sources.append(s.model_copy(update={"path": old}))
        else:
            warnings.warn(f"{s.path} is not at {label}: {s.namespace} is new in this change, so all of it is "
                          "added", stacklevel=3)
    return found.model_copy(update={"sources": sources})


def _paths_at(files: Files, name: str, where: str) -> dict[str, str]:
    """Each namespace's path in the project file *name* of *files*; without one, the root spec as ``api``
    (the setup that needs no project file)."""
    try:
        data = yaml.safe_load(files.read(name)) or {}
    except FileNotFoundError:
        specs = [n for n in SPEC_NAMES if _has(files, n)]
        return {"api": specs[0]} if len(specs) == 1 else {}
    except yaml.YAMLError as e:
        raise ValueError(f"{where}: {e}") from e
    sources = data.get("sources") if isinstance(data, dict) else None
    return {s["namespace"]: s["path"] for s in sources or []
            if isinstance(s, dict) and isinstance(s.get("namespace"), str) and isinstance(s.get("path"), str)}


def _has(files: Files, path: str) -> bool:
    """Whether *path* is in *files*; a directory (a source's include root) counts."""
    try:
        files.read(path)
    except IsADirectoryError:
        return True
    except FileNotFoundError:
        return False
    return True


def _set_up_at(file: Path, rev: str) -> bool:
    """Whether *rev*, if it is an existing git revision, has the project *file*: other refs fail later,
    where they are read."""
    root = file.resolve().parent
    if classify(root, rev) != "revision" or not is_revision(root, rev):
        return True
    try:
        GitFiles(root, rev).read(file.name)
    except FileNotFoundError:
        return False
    return True


@contextmanager
def _exported(root: Path, command: str | None, outputs: list[str],
              *revs: str | None) -> Iterator[list[str | None]]:
    """*revs* after running *command* in each: the working tree stays None, a git revision becomes
    the directory of a temporary checkout of it.

    The folders of *outputs* (the sources' paths) are made first: an ignored ``build/`` is in no
    checkout, and not every exporter makes the folder it writes to."""
    if not command:
        yield list(revs)
        return
    with ExitStack() as stack:
        out: list[str | None] = []
        for rev in revs:
            if rev is not None and classify(root, rev) != "revision":
                raise ValueError(f"--export needs the working tree or a git revision, not {rev!r}")
            where = root if rev is None else stack.enter_context(checkout(root, rev))
            for out_path in outputs:
                folder = (Path(where) / out_path).parent.resolve()
                if folder.is_relative_to(Path(where).resolve()):      # a path outside is left alone
                    folder.mkdir(parents=True, exist_ok=True)
            run = subprocess.run(command, shell=True, cwd=where, capture_output=True, encoding="utf-8",
                                 env=export_env(dict(os.environ), *_own_env()))
            if run.returncode:
                tail = "\n".join((run.stderr or run.stdout).strip().splitlines()[-5:])
                raise ValueError(f"--export at {rev or 'the working tree'}: {command!r} exited with "
                                 f"{run.returncode}" + (f":\n{tail}" if tail else ""))
            out.append(None if rev is None else str(where))
        yield out


def _own_env() -> tuple[str, str]:
    """specprism's own environment: its scripts directory and its prefix."""
    return sysconfig.get_path("scripts"), sys.prefix


def export_env(environ: dict[str, str], scripts: str, prefix: str) -> dict[str, str]:
    """*environ* for an export command.

    ``uvx`` runs specprism in a throwaway tool environment and puts its scripts
    first on PATH, so ``python`` in the command would lack the project's
    packages.  Such an environment is a venv that uv marks ``relocatable = true``
    (a venv from ``uv venv`` is not); its scripts leave PATH unless the caller
    activated it.  Any other setup (a venv, a plain or conda Python, a Docker
    image) runs the command with PATH as it is.
    """
    cfg = Path(prefix) / "pyvenv.cfg"
    tool = cfg.is_file() and re.search(r"(?m)^relocatable\s*=\s*true\s*$", cfg.read_text(encoding="utf-8"))
    if not tool or Path(environ.get("VIRTUAL_ENV") or os.devnull).resolve() == Path(prefix).resolve():
        return environ
    own = Path(scripts).resolve()
    path = [p for p in environ.get("PATH", "").split(os.pathsep) if not p or Path(p).resolve() != own]
    return environ | {"PATH": os.pathsep.join(path)}


def _knowhow_paths(paths: list[Path] | None, project: Project | None) -> list[Path]:
    return paths or ([project.path(project.knowhow)] if project and project.knowhow else [])  # type: ignore[list-item]


def load_knowhow(paths: list[Path] | None, project: Project | None) -> Knowhow:
    """The know-how files given, else the project's."""
    return Knowhow.load(*found) if (found := _knowhow_paths(paths, project)) else Knowhow()


def _ids(paths: list[Path] | None, project: Project, files: Files) -> set[str]:
    """Ids of the know-how entries in *files* (a revision of the project)."""
    rels = []
    for p in _knowhow_paths(paths, project):
        try:
            rels.append(p.resolve().relative_to(project.root).as_posix())
        except ValueError:
            continue                                  # outside the project: not versioned with it
    if not rels:
        return set()
    found = [f for f in files.paths() for r in rels
             if f == r or (f.startswith(f"{r}/") and f.endswith(".knowhow.yaml"))]
    return {i for f in found for i in entry_ids(files.read(f))}


def _active(kh: Knowhow, paths: list[Path] | None, project: Project, base: str | None) -> Knowhow:
    """*kh* without the ``scope: new`` entries the base revision already has."""
    if base is None:
        return kh
    if _is_baseline(project, base):
        old = set(_baseline(project, Path(base))[1].get("knowhow", []))
    else:
        old = _ids(paths, project, files_at(project.root, base))
    return kh.active(old)


# ---------------------------------------------------------------------------
# Operations
# ---------------------------------------------------------------------------

def extract(spec: Path | None = None, config: Path | None = None, rev: str | None = None,
            tuning: Tuning = Tuning()) -> tuple[Document, dict[str, Any]]:
    """The canonical tree, and the header that makes it a stored baseline."""
    found = single(spec, config, rev, tuning)
    header: dict[str, Any] = {"ir": IR_VERSION, "fingerprint": fingerprint(found)}
    if not _is_baseline(found, rev) and (ids := _ids(None, found, files_at(found.root, rev))):
        header["knowhow"] = sorted(ids)
    return load(found, rev), header


def show(selector: str, spec: Path | None = None, config: Path | None = None, rev: str | None = None,
         tuning: Tuning = Tuning()) -> Node:
    """The node at *selector*, following refs (:meth:`Document.resolve`)."""
    node = load(single(spec, config, rev, tuning), rev).resolve(selector)
    if node is None:
        raise ValueError(f"{selector}: no such node")
    return node


def diff(specs: list[Path] | None = None, base: str | None = None, head: str | None = None,
         config: Path | None = None, tuning: Tuning = Tuning()) -> list[Change]:
    """The structural changes from A to B: no know-how, no policy."""
    p = pair(specs, base, head, config, tuning)
    return structural_diff(p.a, p.b, p.project.diff.resolve())


@dataclass(frozen=True)
class Judged:
    verdict: Verdict
    a: Document
    b: Document
    labels: tuple[str, str]
    knowhow: Knowhow                     # the entries that applied


def evaluate(specs: list[Path] | None = None, base: str | None = None, head: str | None = None,
             config: Path | None = None, knowhow: list[Path] | None = None, policy: Path | None = None,
             tuning: Tuning = Tuning(), *, check: bool = False, export: str | None = None) -> Judged:
    """Diff A and B (plus drift with *check*) and judge the changes with know-how and policy.

    With *check*, one spec file or a missing *base* checks one revision.  *export*: see above."""
    p = pair(specs, base, head, config, tuning, single=check, export=export)
    kh = _active(load_knowhow(knowhow, p.project), knowhow, p.project, base)
    options = p.project.diff.resolve()
    changes = structural_diff(p.a, p.b, options) + (drift(kh, p.b, options) if check else [])
    verdict = judge(changes, p.a, p.b, kh, Policy.load(policy or p.project.path(p.project.policy)))
    return Judged(verdict, p.a, p.b, p.labels, kh)


def lint_knowhow(paths: list[Path] | None = None, specs: list[Path] | None = None, config: Path | None = None,
                 base: str | None = None, head: str | None = None, *, ci: bool = False) -> list[Issue]:
    """Check ids and provenance, and that literal selectors exist in *specs* or the revisions."""
    found = None if specs else project(config, required=False)
    revs = [r for r in (base, head) if r] or [None]
    docs = [load(implicit(s), None) for s in specs or ()] or [load(found, r) for r in revs if found]
    return lint(load_knowhow(paths, found), docs, ci=ci)


def stale_knowhow(specs: list[Path] | None = None, base: str | None = None, head: str | None = None,
                  config: Path | None = None, paths: list[Path] | None = None,
                  tuning: Tuning = Tuning()) -> list[KnownChange]:
    """``known_change`` entries that explain nothing between A and B."""
    p = pair(specs, base, head, config, tuning)
    kh = _active(load_knowhow(paths, p.project), paths, p.project, base)
    return stale(kh, structural_diff(p.a, p.b, p.project.diff.resolve()), p.a, p.b)


def lint_rules(refs: list[str], root: Path = Path()) -> list[Issue]:
    """Errors per rule file (see :meth:`RuleFile.load`), or, if there are none, warnings about them together."""
    issues = []
    for ref in refs:
        try:
            RuleFile.load([ref], root)
        except ValueError as e:
            issues.append(Issue("error", ref, message(e)))
    if issues:
        return issues
    return [Issue("warning", ", ".join(refs), w) for w in rules_lint_warnings(RuleFile.load(refs, root))]


def rule_hits(refs: list[str], root: Path = Path(), include: list[str] | None = None,
               exclude: list[str] | None = None, roots: list[str] | None = None) -> list[Hit]:
    """What the rules match in the Python files under *root*, in rule then source order."""
    rules = RuleFile.load(refs, root)
    return list(hits(rules, corpus(files_at(root, None), include or [], exclude or [], roots or ["src"])))
