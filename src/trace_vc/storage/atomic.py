"""The only file writer (WRITE001): tmp + flush + fsync + os.replace, directory moves, leftover sweep."""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from trace_vc.storage import paths

MAX_JSON_BYTES = 64 * 1024
TMP_PREFIX = ".tmp-"


def make_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


def write_bytes_atomic(path: Path, data: bytes) -> None:
    """Write ``data`` to ``path`` so a crash leaves the old file or the new one, never a torn file."""
    make_dir(path.parent)
    tmp = path.with_name(f"{TMP_PREFIX}{path.name}.{os.getpid()}")
    try:
        with open(tmp, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def write_json_atomic(path: Path, obj: Mapping[str, Any]) -> None:
    text = json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False)
    data = text.encode("utf-8")
    if len(data) > MAX_JSON_BYTES:
        raise ValueError(f"JSON document too large ({len(data)} > {MAX_JSON_BYTES} bytes)")
    write_bytes_atomic(path, data)


def move_dir_atomic(src: Path, dst: Path) -> None:
    """Rename ``src`` to ``dst`` (same volume); ``dst`` must not exist."""
    if dst.exists():
        raise FileExistsError(str(dst))
    make_dir(dst.parent)
    os.replace(src, dst)


def move_file_atomic(src: Path, dst: Path) -> None:
    """Rename a file (used to keep a corrupt settings file as ``.bak-<utc>``)."""
    os.replace(src, dst)


def copy_tree(src: Path, dst: Path) -> None:
    """Copy a directory tree (pre-migration backups)."""
    shutil.copytree(src, dst)


def prune_dirs(parent: Path, keep: int) -> None:
    """Delete all but the newest ``keep`` child folders of ``parent`` (sorted by name)."""
    if not parent.is_dir():
        return
    children = sorted(p for p in parent.iterdir() if p.is_dir())
    for old in children[: max(0, len(children) - keep)]:
        shutil.rmtree(old, ignore_errors=True)


def remove_voice_dir(path: Path, voices_root: Path | None = None) -> None:
    """Delete a voice folder. Refuses anything that is not a direct child of the voices folder."""
    root = (voices_root if voices_root is not None else paths.voices_dir()).resolve()
    target = path.resolve()
    if target.parent != root:
        raise ValueError(f"refusing to remove {path}: not a voice folder under {root}")
    shutil.rmtree(target)


def sweep_leftovers(directory: Path) -> int:
    """Remove ``.tmp-*`` files and folders left by a crash. Returns how many were removed."""
    if not directory.is_dir():
        return 0
    removed = 0
    for entry in directory.iterdir():
        if entry.name.startswith(TMP_PREFIX):
            if entry.is_dir():
                shutil.rmtree(entry, ignore_errors=True)
            else:
                entry.unlink(missing_ok=True)
            removed += 1
    return removed


def probe_writable(directory: Path) -> str | None:
    """None if ``directory`` can be created and written; otherwise the problem (for --doctor)."""
    try:
        write_bytes_atomic(directory / f"{TMP_PREFIX}probe", b"ok")
        (directory / f"{TMP_PREFIX}probe").unlink(missing_ok=True)
    except OSError as exc:
        return f"{type(exc).__name__}: {exc}"
    return None


def remove_tree(path: Path) -> None:
    """Best-effort removal of a leftover temporary folder created by this module's callers."""
    shutil.rmtree(path, ignore_errors=True)
