"""A throwaway copy of the repo's checkable files, so guardrail tests can inject one violation at a time."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

from scripts.checks.common import child_env

ROOT = Path(__file__).resolve().parents[2]
COPIED_DIRS = ("src/trace_vc", "tests/fixtures/settings")
COPIED_FILES = ("DEPENDENCIES.md", ".importlinter")
REPO_FOLDERS = {"src", "tests", "third_party", "packaging", "models", ".venv"}


def make_template(destination: Path) -> Path:
    for name in COPIED_DIRS:
        shutil.copytree(ROOT / name, destination / name, ignore=shutil.ignore_patterns("__pycache__"))
    for name in COPIED_FILES:
        shutil.copy2(ROOT / name, destination / name)
    return destination


class Tree:
    """A mutable repo copy rooted at `root` (mirrors `src/trace_vc/...`)."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def write(self, rel: str, text: str) -> Path:
        """Create or overwrite `rel` (package-relative unless it starts with a repo folder name)."""
        path = self._path(rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))  # exact bytes: no newline translation, stable hashes
        return path

    def append(self, rel: str, text: str) -> None:
        path = self._path(rel)
        path.write_text(path.read_text(encoding="utf-8") + "\n" + text, encoding="utf-8")

    def replace(self, rel: str, old: str, new: str) -> None:
        path = self._path(rel)
        content = path.read_text(encoding="utf-8")
        assert old in content, f"{old!r} not found in {rel}: update the guardrail test"
        path.write_bytes(content.replace(old, new, 1).encode("utf-8"))

    def _path(self, rel: str) -> Path:
        """Package-relative (`audio/engine.py`) unless it starts with a repo folder or is a bare file."""
        first = rel.split("/")[0]
        if first in REPO_FOLDERS or ("/" not in rel and not rel.endswith(".py")):
            return self.root / rel
        return self.root / "src" / "trace_vc" / rel

    def lint_imports(self) -> tuple[int, str]:
        """Run import-linter against this copy; (exit code, output)."""
        code = (
            "from importlinter.cli import lint_imports_command as m; "
            "m(args=['--no-cache'], prog_name='lint-imports')"
        )
        env = child_env(ROOT)
        env["PYTHONPATH"] = str(self.root / "src")
        env["COLUMNS"] = "400"
        env["PYTHONIOENCODING"] = "utf-8"
        done = subprocess.run(
            [sys.executable, "-c", code],
            cwd=self.root,
            env=env,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        return done.returncode, done.stdout + done.stderr
