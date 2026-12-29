"""server.json (the MCP Registry entry) stays in step with the package."""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SERVER = json.loads((ROOT / "server.json").read_text())
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]


def test_versions_match_the_package():
    version = PROJECT["version"]
    if re.search(r"[a-z]", version):  # pre-releases are not on PyPI
        return
    assert SERVER["version"] == version
    assert [p["version"] for p in SERVER["packages"]] == [version]


def test_pypi_package_runs_the_server_with_the_mcp_extra():
    (pkg,) = SERVER["packages"]
    assert pkg["registryType"] == "pypi"
    assert pkg["identifier"] == PROJECT["name"]
    assert pkg["transport"] == {"type": "stdio"}
    assert pkg["packageArguments"][0] == {
        "type": "positional",
        "value": "mcp",
        "description": pkg["packageArguments"][0]["description"],
    }
    (with_mcp,) = pkg["runtimeArguments"]
    assert with_mcp["name"] == "--with"
    assert with_mcp["value"] == PROJECT["optional-dependencies"]["mcp"][0]


def test_readme_has_the_ownership_marker():
    marker = f"mcp-name: {SERVER['name']}"
    readme = (ROOT / PROJECT["readme"]).read_text()
    assert re.search(re.escape(marker) + r"(\s|-->|<)", readme)


def test_registry_limits():
    assert SERVER["name"].startswith("io.github.yamaceay/")
    assert len(SERVER["description"]) <= 100
