"""Structure tests: make `scripts.checks` importable and provide a fresh copy of the repo per test."""

from __future__ import annotations

import shutil
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from structure.tree_helpers import Tree, make_template  # noqa: E402


@pytest.fixture(scope="session")
def template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return make_template(tmp_path_factory.mktemp("template"))


@pytest.fixture
def tree(template: Path, tmp_path: Path) -> Tree:
    root = tmp_path / "repo"
    shutil.copytree(template, root)
    return Tree(root)


@pytest.fixture
def make_tree(template: Path, tmp_path: Path) -> Callable[[], Tree]:
    def build() -> Tree:
        root = tmp_path / "repo"
        shutil.rmtree(root, ignore_errors=True)
        shutil.copytree(template, root)
        return Tree(root)

    return build
