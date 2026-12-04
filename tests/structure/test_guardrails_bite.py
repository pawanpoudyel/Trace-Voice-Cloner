"""Every guardrail must bite: a minimal violation is reported with exactly its ID; a clean tree is not.

Each case injects one violation into a copy of the real source tree and runs ONLY the check that owns
the ID. The import-linter contracts are exercised the same way through the real `lint-imports` engine.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
from scripts.checks import (
    deps,
    effects,
    env,
    install_iss,
    leak,
    licenses,
    models,
    names,
    net,
    paths,
    privacy,
    rt_rules,
    schema_snapshot,
    threads,
    vendor,
    writes,
)
from scripts.checks.common import Finding

from structure.tree_helpers import ROOT, Tree

Mutation = Callable[[Tree], None]
Runner = Callable[[Path], list[Finding]]


@dataclass(frozen=True)
class Case:
    name: str
    expected: str  # the one ID the check must report
    runner: Runner
    mutate: Mutation


def _new(rel: str, text: str) -> Mutation:
    return lambda tree: void(tree.write(rel, text))


def void(_: object) -> None:
    return None


def _replace(rel: str, old: str, new: str) -> Mutation:
    return lambda tree: tree.replace(rel, old, new)


RT_PRELUDE = "from trace_vc.audio.rt.marker import rt_callback\n\n\n"


def _rt(body: str) -> Mutation:
    code = (
        RT_PRELUDE
        + "@rt_callback\ndef cb(self, outdata, frames):\n"
        + "".join(f"    {ln}\n" for ln in body.splitlines())
    )
    return _new("audio/rt/bad_callback.py", code)


GOOD_HANDLER = '''"""Minimal edge handler."""

class HotkeyListener:
    def handle_key(self, vk, is_down):
        edge = self._tracker.feed(vk, is_down)
        if edge is Edge.DOWN:
            generation = self._gate.close()
            self._events_put(KeyDown(self._clock.now()), generation)
        elif edge is Edge.UP:
            self._events_put(KeyUp(self._clock.now()), None)
'''
BAD_HANDLER = GOOD_HANDLER.replace(
    "            generation = self._gate.close()\n"
    "            self._events_put(KeyDown(self._clock.now()), generation)\n",
    "            self._events_put(KeyDown(self._clock.now()), 0)\n"
    "            generation = self._gate.close()\n",
)
NO_CLOSE_HANDLER = GOOD_HANDLER.replace(
    "            generation = self._gate.close()\n", "            generation = 0\n"
)

CASES: list[Case] = [
    # LEAK001
    Case(
        "second stream writer",
        "LEAK001",
        leak.run,
        _new(
            "ui/rogue.py",
            "def go(backend, role, endpoint, gate):\n    backend.open_stream(role, endpoint, gate.render)\n",
        ),
    ),
    Case(
        "sounddevice stream",
        "LEAK001",
        leak.run,
        _new("hotkey/rogue.py", "def go(sd):\n    return sd.OutputStream(channels=1)\n"),
    ),
    Case("CABLE name outside roles", "LEAK001", leak.run, _new("ui/cable.py", 'NAME = "CABLE Input"\n')),
    Case(
        "virtual mic bound to a cue",
        "LEAK001",
        leak.run,
        _replace(
            "audio/engine.py",
            "DeviceRole.VIRTUAL_MIC, endpoint, gate.render",
            "DeviceRole.VIRTUAL_MIC, endpoint, self._mixer.render",
        ),
    ),
    Case(
        "virtual mic opened outside the gate function",
        "LEAK001",
        leak.run,
        _replace(
            "audio/engine.py",
            "    def _open_virtual_mic(self, gate: VirtualMicGate)",
            "    def _open_virtual_mic(self, gate: object)",
        ),
    ),
    # LEAK002
    Case(
        "gate opened from the hotkey thread",
        "LEAK002",
        leak.run,
        _new("hotkey/rogue.py", "def go(gate):\n    gate.open(1)\n"),
    ),
    Case(
        "open_gate called by the ui",
        "LEAK002",
        leak.run,
        _new("ui/rogue.py", "def go(audio):\n    audio.open_gate()\n"),
    ),
    # LEAK003
    Case("events posted before gate.close()", "LEAK003", leak.run, _new("hotkey/rawinput.py", BAD_HANDLER)),
    Case(
        "DOWN branch without gate.close()", "LEAK003", leak.run, _new("hotkey/rawinput.py", NO_CLOSE_HANDLER)
    ),
    # RT002..RT006
    Case("with in a callback", "RT002", rt_rules.run, _rt("with self._lock:\n    pass")),
    Case("sleep in a callback", "RT002", rt_rules.run, _rt("sleep(0.001)")),
    Case("queue put in a callback", "RT002", rt_rules.run, _rt("self._queue.put(1)")),
    Case("lock acquire in a callback", "RT002", rt_rules.run, _rt("self._lock.acquire()")),
    Case("print in a callback", "RT003", rt_rules.run, _rt("print(frames)")),
    Case("open in a callback", "RT003", rt_rules.run, _rt('open("x")')),
    Case("log call in a callback", "RT003", rt_rules.run, _rt('log.event("x")')),
    Case("np.zeros in a callback", "RT004", rt_rules.run, _rt("tmp = np.zeros(480)")),
    Case("astype in a callback", "RT004", rt_rules.run, _rt("tmp = outdata.astype(float)")),
    Case("concatenate in a callback", "RT004", rt_rules.run, _rt("tmp = np.concatenate((outdata, outdata))")),
    Case("copy in a callback", "RT004", rt_rules.run, _rt("tmp = outdata.copy()")),
    Case("comprehension in a callback", "RT005", rt_rules.run, _rt("tmp = [x for x in range(3)]")),
    Case("f-string in a callback", "RT005", rt_rules.run, _rt('tmp = f"{frames}"')),
    Case(
        "unmarked stream callback",
        "RT006",
        rt_rules.run,
        _new(
            "audio/rogue.py",
            "def go(backend, role, endpoint, tap):\n"
            "    backend.open_stream(role, endpoint, tap.unmarked_callback)\n",
        ),
    ),
    Case(
        "opaque stream callback",
        "RT006",
        rt_rules.run,
        _new(
            "audio/rogue.py",
            "def go(backend, role, endpoint, cb):\n    backend.open_stream(role, endpoint, cb)\n",
        ),
    ),
    # NAME
    Case("bare mic", "NAME001", names.run, _new("ui/rogue.py", "mic = 1\n")),
    Case(
        "bare device parameter",
        "NAME001",
        names.run,
        _new("ui/rogue.py", "def go(device):\n    return device\n"),
    ),
    Case("bare output", "NAME001", names.run, _new("ui/rogue.py", "output = 1\n")),
    Case("bare input", "NAME001", names.run, _new("ui/rogue.py", "def go():\n    return input()\n")),
    Case("ambiguous output_device", "NAME002", names.run, _new("ui/rogue.py", "output_device = 1\n")),
    Case("ambiguous main_mic", "NAME002", names.run, _new("ui/rogue.py", "main_mic = 1\n")),
    # PRIV
    Case(
        "wave written outside voices",
        "PRIV001",
        privacy.run,
        _new("core/rogue.py", 'import wave\n\n\ndef go(p):\n    return wave.open(p, "wb")\n'),
    ),
    Case(
        "np.save of audio",
        "PRIV001",
        privacy.run,
        _new("audio/rogue.py", "import numpy as np\n\n\ndef go(p, a):\n    np.save(p, a)\n"),
    ),
    Case(
        "torch.save",
        "PRIV001",
        privacy.run,
        _new("infer/rogue.py", "def go(torch, p, a):\n    torch.save(a, p)\n"),
    ),
    Case(
        "pickle.dump",
        "PRIV001",
        privacy.run,
        _new("infer/rogue.py", "import pickle\n\n\ndef go(f, a):\n    pickle.dump(a, f)\n"),
    ),
    Case(
        "keystroke logged",
        "PRIV002",
        privacy.run,
        _new("hotkey/rogue.py", 'def go(log, vk):\n    log.event("key", vk=vk)\n'),
    ),
    Case("logging imported in hotkey", "PRIV002", privacy.run, _new("hotkey/rogue.py", "import logging\n")),
    Case("print in hotkey", "PRIV002", privacy.run, _new("hotkey/rogue.py", "def go(vk):\n    print(vk)\n")),
    # WRITE001
    Case(
        "open for writing",
        "WRITE001",
        writes.run,
        _new("core/rogue.py", 'def go(p):\n    open(p, "w").close()\n'),
    ),
    Case("write_text", "WRITE001", writes.run, _new("ui/rogue.py", 'def go(p):\n    p.write_text("x")\n')),
    Case("write_bytes", "WRITE001", writes.run, _new("ui/rogue.py", "def go(p):\n    p.write_bytes(b'x')\n")),
    Case(
        "json.dump",
        "WRITE001",
        writes.run,
        _new("ui/rogue.py", "import json\n\n\ndef go(f):\n    json.dump({}, f)\n"),
    ),
    Case(
        "shutil.rmtree",
        "WRITE001",
        writes.run,
        _new("ui/rogue.py", "import shutil\n\n\ndef go(p):\n    shutil.rmtree(p)\n"),
    ),
    Case(
        "log handler outside diag/log.py",
        "WRITE001",
        writes.run,
        _new(
            "ui/rogue.py",
            "from logging.handlers import RotatingFileHandler\n\n\n"
            "def go(p):\n    return RotatingFileHandler(p)\n",
        ),
    ),
    # PATH001
    Case("tempfile", "PATH001", paths.run, _new("ui/rogue.py", "import tempfile\n")),
    Case("APPDATA", "PATH001", paths.run, _new("ui/rogue.py", 'import os\n\nX = os.environ["APPDATA"]\n')),
    Case(
        "expanduser", "PATH001", paths.run, _new("ui/rogue.py", 'import os\n\nX = os.path.expanduser("~")\n')
    ),
    Case("Program Files", "PATH001", paths.run, _new("ui/rogue.py", 'X = "C:\\\\Program Files\\\\x"\n')),
    # NET001 (AST part), PICKLE001
    Case(
        "hf_hub_download",
        "NET001",
        net.run,
        _new("infer/rogue.py", "def go(hf_hub_download):\n    hf_hub_download('a', 'b')\n"),
    ),
    Case(
        "snapshot_download",
        "NET001",
        net.run,
        _new("infer/rogue.py", "def go(snapshot_download):\n    snapshot_download('a')\n"),
    ),
    Case(
        "from_pretrained online",
        "NET001",
        net.run,
        _new("infer/rogue.py", "def go(Model):\n    return Model.from_pretrained('a')\n"),
    ),
    Case(
        "torch.load",
        "PICKLE001",
        net.run,
        _new("infer/rogue.py", "def go(torch, p):\n    return torch.load(p)\n"),
    ),
    Case(
        "pickle.loads",
        "PICKLE001",
        net.run,
        _new("storage/rogue.py", "import pickle\n\n\ndef go(b):\n    return pickle.loads(b)\n"),
    ),
    Case("dill", "PICKLE001", net.run, _new("storage/rogue.py", "import dill\n")),
    Case(
        "torch.load in third_party",
        "PICKLE001",
        net.run,
        _new("third_party/seed_vc/x.py", "def go(torch, p):\n    return torch.load(p, weights_only=True)\n"),
    ),
    # EFFECT001
    Case(
        "effect without a handler",
        "EFFECT001",
        effects.run,
        lambda t: t.append("core/session.py", "\n\nclass OrphanEffect(Effect):\n    pass\n"),
    ),
    Case(
        "handler for a non-effect",
        "EFFECT001",
        effects.run,
        lambda t: t.append("app/controller.py", "\nEFFECT_HANDLERS[object] = _open_gate\n"),
    ),
    # THREAD001
    Case(
        "threading.Thread",
        "THREAD001",
        threads.run,
        _new("audio/rogue.py", "import threading\n\n\ndef go(f):\n    threading.Thread(target=f).start()\n"),
    ),
    Case(
        "Thread subclass",
        "THREAD001",
        threads.run,
        _new("storage/rogue.py", "import threading\n\n\nclass Worker(threading.Thread):\n    pass\n"),
    ),
    Case(
        "ThreadPoolExecutor",
        "THREAD001",
        threads.run,
        _new(
            "storage/rogue.py",
            "from concurrent.futures import ThreadPoolExecutor\n\n\n"
            "def go():\n    return ThreadPoolExecutor()\n",
        ),
    ),
    Case(
        "ui imported by an adapter",
        "THREAD001",
        threads.run,
        _new("storage/rogue.py", "from trace_vc.ui import bridge\n"),
    ),
    Case("tkinter outside ui", "THREAD001", threads.run, _new("core/rogue.py", "import tkinter\n")),
    # MODEL001
    Case(
        "engine built directly",
        "MODEL001",
        models.run,
        _new(
            "app/rogue.py",
            "from trace_vc.infer.engines.fake import FakeEngine\n\n\ndef go():\n    return FakeEngine()\n",
        ),
    ),
    Case(
        "identity engine built directly",
        "MODEL001",
        models.run,
        _new("infer/rogue.py", "def go(IdentityEngine):\n    return IdentityEngine()\n"),
    ),
    # SCHEMA001
    Case(
        "settings field added without a bump",
        "SCHEMA001",
        schema_snapshot.run,
        _replace(
            "core/settings.py",
            "    sounds: bool = True\n",
            "    sounds: bool = True\n    volume: float = 1.0\n",
        ),
    ),
    Case(
        "default changed without a bump",
        "SCHEMA001",
        schema_snapshot.run,
        _replace("core/settings.py", "    sounds: bool = True\n", "    sounds: bool = False\n"),
    ),
    Case(
        "version bumped without snapshot, migration, fixture",
        "SCHEMA001",
        schema_snapshot.run,
        _replace("core/settings.py", "SCHEMA_VERSION = 2", "SCHEMA_VERSION = 3"),
    ),
]


def _ids(findings: list[Finding]) -> set[str]:
    return {f.id for f in findings}


@pytest.mark.parametrize("case", CASES, ids=[f"{c.expected}-{c.name}" for c in CASES])
def test_violation_is_reported_with_its_id(case: Case, tree: Tree) -> None:
    case.mutate(tree)
    findings = case.runner(tree.root)
    assert _ids(findings) == {case.expected}, [str(f) for f in findings]
    assert all(f"docs/RULES.md#{case.expected}" in str(f) for f in findings)


CHECK_RUNNERS: dict[str, Runner] = {
    "leak": leak.run,
    "rt_rules": rt_rules.run,
    "names": names.run,
    "privacy": privacy.run,
    "writes": writes.run,
    "paths": paths.run,
    "net": net.run,
    "effects": effects.run,
    "threads": threads.run,
    "models": models.run,
    "schema_snapshot": schema_snapshot.run,
}


@pytest.mark.parametrize("name", sorted(CHECK_RUNNERS))
def test_clean_tree_reports_nothing(name: str, tree: Tree) -> None:
    assert CHECK_RUNNERS[name](tree.root) == []


def test_clean_variants_are_accepted(tree: Tree) -> None:
    """The sanctioned shapes next to each violation must not trip the check."""
    tree.write("hotkey/rawinput.py", GOOD_HANDLER)
    tree.write("hotkey/okay.py", 'def go(log):\n    log.event("hotkey_set", name="F9")\n')
    tree.write(
        "infer/okay.py", "def go(Model):\n    return Model.from_pretrained('a', local_files_only=True)\n"
    )
    tree.write(
        "audio/rt/okay.py",
        RT_PRELUDE
        + "@rt_callback\ndef cb(self, outdata, frames):\n    outdata.fill(0.0)\n    self._ring.drain()\n",
    )
    assert leak.run(tree.root) == []
    assert privacy.run(tree.root) == []
    assert net.run(tree.root) == []
    assert rt_rules.run(tree.root) == []


def test_schema_change_with_version_migration_and_fixture_is_accepted(tree: Tree) -> None:
    tree.replace("core/settings.py", "SCHEMA_VERSION = 2", "SCHEMA_VERSION = 3")
    tree.replace(
        "core/settings.py", "    sounds: bool = True\n", "    sounds: bool = True\n    volume: float = 1.0\n"
    )
    tree.replace(
        "storage/migrations.py",
        "SETTINGS_MIGRATIONS: dict[int, Migration] = {1: _settings_v1_to_v2}",
        "SETTINGS_MIGRATIONS: dict[int, Migration] = {1: _settings_v1_to_v2, 2: lambda raw: raw}",
    )
    current = schema_snapshot.current_shape(tree.root)
    assert current is not None
    version, shape = current
    tree.write(
        f"tests/fixtures/settings/schema_v{version}.json", schema_snapshot.snapshot_text(version, shape)
    )
    assert _ids(schema_snapshot.run(tree.root)) == {"SCHEMA001"}  # still no fixture for v2
    tree.write("tests/fixtures/settings/settings_v2.json", json.dumps({"schema_version": 2}))
    assert schema_snapshot.run(tree.root) == []


# ---- ENV001, DEP001, LICENSE001, VENDOR001, INSTALL001 (file-based checks)


def test_env001_python_outside_the_repo(tree: Tree) -> None:
    tree.write(".venv/pyvenv.cfg", "home = C:\\Python312\nversion = 3.12.1\n")
    assert _ids(env.run(tree.root)) == {"ENV001"}


def test_env001_python_inside_the_repo_is_accepted(tree: Tree) -> None:
    home = tree.root / ".cache" / "python" / "cpython-3.12"
    home.mkdir(parents=True)
    tree.write(".venv/pyvenv.cfg", f"home = {home}\nversion = 3.12.1\n")
    assert env.run(tree.root) == []


def _table_names(root: Path) -> set[str]:
    return {deps.normalize(cells[0]) for _, cells in deps.table_rows(root)}


def test_dep001_package_without_a_row(tree: Tree) -> None:
    text = (tree.root / "DEPENDENCIES.md").read_text(encoding="utf-8")
    kept = [ln for ln in text.splitlines() if not ln.startswith("| einops ")]
    assert len(kept) < len(text.splitlines())
    (tree.root / "DEPENDENCIES.md").write_text("\n".join(kept) + "\n", encoding="utf-8")
    exported = _table_names(ROOT)  # the real export set includes einops
    findings = deps.run(tree.root, export_names=lambda _root: exported)
    assert _ids(findings) == {"DEP001"}
    assert "einops" in findings[0].message and "owner approval" in findings[0].message


def test_dep001_clean_tree(tree: Tree) -> None:
    exported = _table_names(ROOT) - {"uv-build"}
    assert deps.run(tree.root, export_names=lambda _root: exported) == []


def test_dep001_build_group_row_is_not_an_allowlist_entry(tree: Tree) -> None:
    (tree.root / "DEPENDENCIES.md").write_text(
        "| package | v | licence | m | d | o | p | group | status |\n|---|---|---|---|---|---|---|---|---|\n"
        "| tool | 1 | MIT | x | d | none | p | build | s |\n",
        encoding="utf-8",
    )
    assert _ids(deps.run(tree.root, export_names=lambda _root: {"tool"})) == {"DEP001"}


def test_dep001_real_export_names_are_read() -> None:
    names_in_lock = deps.uv_export_names(ROOT)
    assert {"numpy", "torch", "sounddevice"} <= names_in_lock


def test_license001_row_without_licence(tree: Tree) -> None:
    (tree.root / "DEPENDENCIES.md").write_text(
        "| package | v | licence | m | d | o | p | group | status |\n|---|---|---|---|---|---|---|---|---|\n"
        "| thing | 1 |  | x | d | none | p | runtime | s |\n",
        encoding="utf-8",
    )
    assert _ids(licenses.run(tree.root)) == {"LICENSE001"}


def test_license001_manifest_entry_without_spdx(tree: Tree) -> None:
    tree.write(
        "models/manifest.toml",
        '[[file]]\npath = "a.safetensors"\nsha256 = "00"\nlicense = "not a licence!"\n',
    )
    assert _ids(licenses.run(tree.root)) == {"LICENSE001"}
    tree.write(
        "models/manifest.toml", '[[file]]\npath = "a.safetensors"\nsha256 = "00"\nlicense = "GPL-3.0-only"\n'
    )
    assert licenses.run(tree.root) == []


def test_vendor001_edit_missing_row_and_patch_row(tree: Tree) -> None:
    import hashlib

    original = b"x = 1\n"
    digest = hashlib.sha256(original).hexdigest()
    tree.write("third_party/seed_vc/mod.py", original.decode())
    tree.write(
        "third_party/seed_vc/VENDORED.md",
        f"# Vendored\n\n## Files\n| file | sha256 |\n|---|---|\n| mod.py | {digest} |\n",
    )
    assert vendor.run(tree.root) == []
    tree.write("third_party/seed_vc/mod.py", "x = 2\n")
    assert _ids(vendor.run(tree.root)) == {"VENDOR001"}
    patched = hashlib.sha256(b"x = 2\n").hexdigest()
    manifest = tree.root / "third_party/seed_vc/VENDORED.md"
    manifest.write_text(
        manifest.read_text(encoding="utf-8")
        + f"\n## Patches\n| file | sha256 | why |\n|---|---|---|\n| mod.py | {patched} | tweak |\n",
        encoding="utf-8",
    )
    assert vendor.run(tree.root) == []
    tree.write("third_party/seed_vc/extra.py", "y = 1\n")
    assert _ids(vendor.run(tree.root)) == {"VENDOR001"}


def test_vendor001_missing_vendored_md(tree: Tree) -> None:
    tree.write("third_party/seed_vc/mod.py", "x = 1\n")
    assert _ids(vendor.run(tree.root)) == {"VENDOR001"}


ISS_HEAD = "[Setup]\nAppName=Trace\n\n"


@pytest.mark.parametrize(
    "rule",
    [
        'Type: filesandordirs; Name: "{app}\\*"',
        'Type: filesandordirs; Name: "{app}"',
        'Type: filesandordirs; Name: "{app}\\data"',
        'Type: files; Name: "{app}\\data\\*.json"',
        'Type: filesandordirs; Name: "{app}\\d*"',
    ],
)
@pytest.mark.parametrize("section", ["InstallDelete", "UninstallDelete"])
def test_install001_rule_matching_data(tree: Tree, section: str, rule: str) -> None:
    tree.write("packaging/installer.iss", f"{ISS_HEAD}[{section}]\n{rule}\n")
    assert _ids(install_iss.run(tree.root)) == {"INSTALL001"}


def test_install001_safe_rules_and_missing_file(tree: Tree) -> None:
    assert install_iss.run(tree.root) == []  # no installer yet: vacuous pass
    tree.write(
        "packaging/installer.iss",
        f'{ISS_HEAD}[InstallDelete]\nType: filesandordirs; Name: "{{app}}\\runtime"\n'
        f'Type: filesandordirs; Name: "{{app}}\\models"\n\n[Files]\nSource: "x"; DestDir: "{{app}}"\n',
    )
    assert install_iss.run(tree.root) == []


# ---- import-linter contracts (G1, RT001, NET001) through the real engine

LINT_CASES: list[tuple[str, str, str, str]] = [
    # (case id, contract name fragment, file, content)
    (
        "core-imports-adapter",
        "G1 LAYER: app and tools above the adapters",
        "core/rogue.py",
        "from trace_vc.audio import backend\n",
    ),
    (
        "adapter-imports-app",
        "G1 LAYER: app and tools above the adapters",
        "storage/rogue.py",
        "from trace_vc.app import threads\n",
    ),
    (
        "ui-imports-audio",
        "G1 LAYER: adapters are independent",
        "ui/rogue.py",
        "from trace_vc.audio import backend\n",
    ),
    (
        "storage-imports-infer",
        "G1 LAYER: adapters are independent",
        "storage/rogue.py",
        "from trace_vc.infer import worker\n",
    ),
    (
        "core-imports-tkinter",
        "G1 LAYER: core imports only the stdlib and numpy",
        "core/rogue.py",
        "import tkinter\n",
    ),
    (
        "core-imports-torch",
        "G1 LAYER: core imports only the stdlib and numpy",
        "core/rogue.py",
        "import torch\n",
    ),
    (
        "core-imports-threading",
        "G1 LAYER: core imports only the stdlib and numpy",
        "core/rogue.py",
        "import threading\n",
    ),
    ("torch-outside-infer", "G1 LAYER: only infer imports torch", "ui/rogue.py", "import torch\n"),
    (
        "sounddevice-outside-backend",
        "G1 LAYER: only audio.backend imports sounddevice",
        "audio/rogue.py",
        "import sounddevice\n",
    ),
    ("tkinter-outside-ui", "G1 LAYER: only ui imports tkinter", "audio/rogue.py", "import tkinter\n"),
    (
        "ctypes-outside-hotkey",
        "G1 LAYER: only hotkey and app.single_instance use ctypes",
        "ui/rogue.py",
        "import ctypes\n",
    ),
    ("rt-imports-logging", "RT001", "audio/rt/rogue.py", "import logging\n"),
    ("rt-imports-threading", "RT001", "audio/rt/rogue.py", "import threading\n"),
    ("rt-imports-queue", "RT001", "audio/rt/rogue.py", "import queue\n"),
    ("rt-imports-time", "RT001", "audio/rt/rogue.py", "import time\n"),
    ("rt-imports-torch", "RT001", "audio/rt/rogue.py", "import torch\n"),
    ("rt-imports-core", "RT001", "audio/rt/rogue.py", "from trace_vc.core import types\n"),
    ("net-requests", "NET001", "storage/rogue.py", "import requests\n"),
    ("net-urllib-request", "NET001", "storage/rogue.py", "import urllib.request\n"),
    ("net-httpx", "NET001", "infer/rogue.py", "import httpx\n"),
    ("net-socket", "NET001", "ui/rogue.py", "import socket\n"),
]


def test_import_contracts_pass_on_a_clean_copy(tree: Tree) -> None:
    code, output = tree.lint_imports()
    assert code == 0, output
    assert "0 broken" in output


@pytest.mark.parametrize("fragment_and_case", LINT_CASES, ids=[c[0] for c in LINT_CASES])
def test_import_contract_bites(fragment_and_case: tuple[str, str, str, str], tree: Tree) -> None:
    _, fragment, rel, content = fragment_and_case
    tree.write(rel, content)
    code, output = tree.lint_imports()
    assert code != 0, output
    broken = [ln for ln in re.sub(r"\s*\n\s*", " ", output).split("BROKEN")[:-1]]
    assert any(fragment in segment.split("KEPT")[-1] for segment in broken), output


def test_net001_whitelists_only_the_offline_guard(tree: Tree) -> None:
    """diag/offline.py imports socket (documented ignore); the same import elsewhere in diag fails."""
    code, output = tree.lint_imports()
    assert code == 0, output
    tree.write("diag/rogue.py", "import socket\n")
    code, output = tree.lint_imports()
    assert code != 0 and "NET001" in output


# ---- coverage of the rules document

DOCUMENTED_ELSEWHERE = {"SIZE001"}  # a build step in slice 5: documented, no check yet


def _documented_ids() -> set[str]:
    text = (ROOT / "docs" / "RULES.md").read_text(encoding="utf-8")
    return set(re.findall(r"^## ([A-Z]+\d{3})\s*$", text, flags=re.MULTILINE))


def test_every_documented_rule_has_a_biting_case() -> None:
    covered = {c.expected for c in CASES}
    covered |= {"ENV001", "DEP001", "LICENSE001", "VENDOR001", "INSTALL001"}  # file-based tests above
    covered |= {"RT001", "NET001"}  # import contracts above
    covered |= {"G1"}  # `G1 LAYER` contracts
    documented = {i for i in _documented_ids() if i not in DOCUMENTED_ELSEWHERE}
    assert documented - covered == set(), "documented rule without a bite test"
    assert covered - documented - {"G1"} == set(), "bite test for an undocumented rule"
