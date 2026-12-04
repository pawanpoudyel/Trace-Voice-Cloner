"""Every structural check and every import contract passes on the real repository."""

from __future__ import annotations

import pytest
from scripts.checks import CHECKS

from structure.tree_helpers import ROOT, Tree


@pytest.mark.parametrize("name", sorted(CHECKS))
def test_check_passes_on_the_repo(name: str) -> None:
    findings = CHECKS[name](ROOT)
    assert findings == [], "\n".join(str(f) for f in findings)


def test_import_contracts_pass_on_the_repo() -> None:
    code, output = Tree(ROOT).lint_imports()
    assert code == 0, output


def test_every_check_module_is_registered() -> None:
    modules = {p.stem for p in (ROOT / "scripts" / "checks").glob("*.py")} - {"__init__", "common"}
    registered = {fn.__module__.rsplit(".", 1)[-1] for fn in CHECKS.values()}
    assert modules == registered
