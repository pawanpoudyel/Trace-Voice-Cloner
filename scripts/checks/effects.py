"""EFFECT001: set(Effect subclasses) == set(EFFECT_HANDLERS), checked in a child process."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from scripts.checks.common import Finding, child_env

PROBE = """
import json
import sys
sys.path.insert(0, sys.argv[1])
from trace_vc.core import session
from trace_vc.app import controller

def subclasses(base):
    out = set()
    for sub in base.__subclasses__():
        out.add(sub)
        out |= subclasses(sub)
    return out

effects = {c.__name__ for c in subclasses(session.Effect)}
handled = {c.__name__ for c in controller.EFFECT_HANDLERS}
print(json.dumps({"missing": sorted(effects - handled), "extra": sorted(handled - effects)}))
"""


def run(root: Path) -> list[Finding]:
    done = subprocess.run(
        [sys.executable, "-c", PROBE, str(root / "src")],
        cwd=root,
        env=child_env(root),
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    where = "src/trace_vc/app/controller.py"
    if done.returncode != 0:
        return [
            Finding(
                "EFFECT001",
                where,
                1,
                f"could not import session/controller: {done.stderr.strip().splitlines()[-1:]}",
            )
        ]
    result = json.loads(done.stdout.strip().splitlines()[-1])
    found = [
        Finding("EFFECT001", where, 1, f"Effect {name} has no entry in EFFECT_HANDLERS")
        for name in result["missing"]
    ]
    found += [
        Finding("EFFECT001", where, 1, f"EFFECT_HANDLERS lists {name}, which is not an Effect subclass")
        for name in result["extra"]
    ]
    return found
