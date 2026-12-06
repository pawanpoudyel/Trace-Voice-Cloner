"""Small release build rules and notices."""

import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.build import matches
from scripts.gen_third_party import generate


def test_prune_patterns() -> None:
    assert matches("Lib/site-packages/a/__pycache__", "**/__pycache__")
    assert matches("x/torch/include", "**/torch/include")
    assert matches("foo.lib", "**/*.lib")
    assert not matches("x/torch/lib/cuda.dll", "**/*.lib")


def test_notice_uses_sources() -> None:
    notice = generate(
        "| pkg | 1 | MIT |",
        '[[file]]\npath="a"\nlicense="MIT"\nsource="https://example.org"',
        {"vendor": "licence"},
    )
    assert "| pkg | 1 | MIT |" in notice
    assert "a: MIT — https://example.org" in notice
    assert "vendor" in notice and "licence" in notice


def test_prune_config_parses() -> None:
    config = tomllib.loads(
        (Path(__file__).resolve().parents[2] / "packaging/prune.toml").read_text(encoding="utf-8")
    )
    assert all(rule["pattern"] and rule["reason"] for rule in config["rule"])
