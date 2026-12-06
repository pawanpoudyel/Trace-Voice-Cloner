"""The panel takes ranges and defaults from the core tuning helpers."""

import ast
from pathlib import Path


def test_panel_has_no_tuning_number_literals() -> None:
    source = Path("src/trace_vc/ui/tuning_panel.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    forbidden = {0.7, 0.3, 1.3, 0.05, 40, 12, 0.5}
    assert not any(
        isinstance(node, ast.Constant) and type(node.value) in (int, float) and node.value in forbidden
        for node in ast.walk(tree)
    )
