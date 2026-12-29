"""The package seen from outside: its folders, which one uses which, and its version."""

import ast
import tomllib
from pathlib import Path

import pytest

import finnet_analytics

ROOT = Path(__file__).parents[1]
PACKAGE = Path(finnet_analytics.__file__).parent

# Each folder uses only those before it.
FOLDERS = ["contracts", "cutoff", "connectors", "runners", "summaries"]


def folders_used_by(source: str, inside: str) -> set[str]:
    """The folders of the package that a file of the folder `inside` imports."""
    used = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            # `from . import x` is the folder itself, and each dot more goes one folder up.
            above = ["finnet_analytics", inside][: 3 - node.level] if node.level else []
            base = ".".join([*above, *([node.module] if node.module else [])])
            names = [f"{base}.{alias.name}" for alias in node.names]
        else:
            continue
        for name in names:
            parts = name.split(".")
            if parts[0] == "finnet_analytics":
                used.add(parts[1] if len(parts) > 1 and parts[1] in FOLDERS else "the root")
    return used


def test_ac_014_the_package_has_its_five_folders():
    found = {path.parent.name for path in PACKAGE.glob("*/__init__.py")}
    assert found == set(FOLDERS)
    assert [path.name for path in PACKAGE.glob("*.py")] == ["__init__.py"]


@pytest.mark.parametrize("folder", FOLDERS)
def test_ac_014_each_folder_uses_only_those_before_it(folder):
    allowed = set(FOLDERS[: FOLDERS.index(folder) + 1])
    for path in (PACKAGE / folder).rglob("*.py"):
        assert folders_used_by(path.read_text(encoding="utf-8"), folder) <= allowed, path


@pytest.mark.parametrize(
    ("source", "used"),
    [
        ("from finnet_analytics.runners import x", {"runners"}),
        ("from finnet_analytics import summaries", {"summaries"}),
        ("import finnet_analytics.connectors.base as b", {"connectors"}),
        ("from finnet_analytics import filter_up_to_cutoff", {"the root"}),
        ("from ..summaries import x", {"summaries"}),
        ("from .guard import x", {"cutoff"}),
        ("from . import guard", {"cutoff"}),
        ("import polars\nfrom datetime import date", set()),
    ],
)
def test_ac_014_every_way_of_importing_is_seen(source, used):
    assert folders_used_by(source, "cutoff") == used


def test_ac_016_the_environment_is_fixed():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert project["requires-python"] == ">=3.12"
    assert (ROOT / ".python-version").read_text(encoding="utf-8").strip() == "3.12"
    assert (ROOT / "uv.lock").is_file()


def test_ac_017_the_version_is_the_same_everywhere():
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    citation = (ROOT / "CITATION.cff").read_text(encoding="utf-8").splitlines()
    assert [line for line in citation if line.startswith("version:")] == [f'version: "{version}"']
