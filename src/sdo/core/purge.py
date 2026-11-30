"""Dormant project build artifact sweeper (inspired by kondo, npkill, and Mole)."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any, Dict, List, Set

from ..config import is_whitelisted, load_whitelist
from .recycler import safe_recycle
from .system import (
    DiskReconciliation,
    SYSTEM_EXCLUDED_DIRS,
    format_size,
    get_dir_size,
    is_junction_or_reparse,
)

# Artifact directory names paired with sibling project marker files to avoid false positives
ARTIFACT_RULES: Dict[str, Set[str]] = {
    "node_modules": {"package.json"},
    ".next": {"package.json", "next.config.js", "next.config.mjs", "next.config.ts"},
    ".nuxt": {"package.json", "nuxt.config.ts", "nuxt.config.js"},
    ".turbo": {"package.json", "turbo.json"},
    "dist": {"package.json", "pyproject.toml", "Cargo.toml", "tsconfig.json"},
    "build": {"pyproject.toml", "setup.py", "build.gradle", "build.gradle.kts", "CMakeLists.txt"},
    "target": {"Cargo.toml", "pom.xml"},
    ".venv": {"pyproject.toml", "requirements.txt", "setup.py", "Pipfile"},
    "venv": {"pyproject.toml", "requirements.txt", "setup.py"},
    "__pycache__": set(),  # Always safe cache
    ".pytest_cache": set(),
    ".mypy_cache": set(),
    ".ruff_cache": set(),
    ".gradle": {"build.gradle", "build.gradle.kts", "settings.gradle"},
}


def _project_last_modified_days(project_dir: str, now_ts: float) -> float:
    """Estimate project dormancy by inspecting top-level non-artifact files."""
    latest = 0.0
    try:
        with os.scandir(project_dir) as it:
            for entry in it:
                if entry.name in ARTIFACT_RULES or entry.name.startswith(".git"):
                    continue
                try:
                    mtime = entry.stat(follow_symlinks=False).st_mtime
                    if mtime > latest:
                        latest = mtime
                except Exception:
                    pass
    except Exception:
        pass
    if latest <= 0:
        try:
            latest = os.stat(project_dir).st_mtime
        except Exception:
            return 0.0
    return max(0.0, (now_ts - latest) / 86400.0)


def scan_dormant_artifacts(
    root_path: str | Path,
    min_days: int = 30,
    min_size_mb: float = 10.0,
    max_depth: int = 5,
) -> List[Dict[str, Any]]:
    """Scan workspace tree for dormant build/dependency artifacts."""
    root_str = os.path.abspath(str(root_path))
    if not os.path.isdir(root_str):
        return []

    wl = load_whitelist()
    now_ts = time.time()
    min_bytes = int(min_size_mb * 1024 * 1024)
    hits: List[Dict[str, Any]] = []

    def _walk(current: str, depth: int) -> None:
        if depth > max_depth:
            return
        try:
            entries = list(os.scandir(current))
        except Exception:
            return

        sibling_names = {e.name for e in entries}
        for entry in entries:
            if not entry.is_dir(follow_symlinks=False):
                continue
            low = entry.name.lower()
            if low in SYSTEM_EXCLUDED_DIRS or entry.name == ".git":
                continue
            if is_junction_or_reparse(entry) or is_whitelisted(entry.path, wl):
                continue

            if entry.name in ARTIFACT_RULES:
                markers = ARTIFACT_RULES[entry.name]
                if not markers or (markers & sibling_names):
                    dormant_days = _project_last_modified_days(current, now_ts)
                    if dormant_days >= min_days:
                        sz = get_dir_size(entry.path)
                        if sz >= min_bytes:
                            hits.append(
                                {
                                    "artifact": entry.name,
                                    "project": current,
                                    "path": entry.path,
                                    "dormant_days": round(dormant_days, 1),
                                    "size_bytes": sz,
                                    "size_str": format_size(sz),
                                }
                            )
                # Do not recurse inside artifact directories
                continue

            _walk(entry.path, depth + 1)

    _walk(root_str, 0)
    hits.sort(key=lambda x: x["size_bytes"], reverse=True)
    return hits


def purge_artifacts(
    root_path: str | Path,
    min_days: int = 30,
    min_size_mb: float = 10.0,
    max_depth: int = 5,
    execute: bool = False,
) -> Dict[str, Any]:
    """Scan and optionally recycle dormant project build artifacts."""
    hits = scan_dormant_artifacts(root_path, min_days=min_days, min_size_mb=min_size_mb, max_depth=max_depth)
    total_bytes = sum(h["size_bytes"] for h in hits)
    drive = os.path.splitdrive(os.path.abspath(str(root_path)))[0].rstrip(":") or "C"

    if not execute or not hits:
        return {
            "dry_run": not execute,
            "root": os.path.abspath(str(root_path)),
            "min_days": min_days,
            "min_size_mb": min_size_mb,
            "count": len(hits),
            "total_bytes": total_bytes,
            "total_str": format_size(total_bytes),
            "hits": hits,
        }

    recycled = 0
    failed = 0
    with DiskReconciliation(f"Purge dormant artifacts ({os.path.basename(str(root_path))})", drive):
        for h in hits:
            res = safe_recycle(
                h["path"],
                reason=f"Dormant {h['artifact']} ({h['dormant_days']}d inactive)",
                write_memo=False,
            )
            h["recycled"] = res.get("ok", False)
            if h["recycled"]:
                recycled += 1
            else:
                failed += 1

    return {
        "dry_run": False,
        "root": os.path.abspath(str(root_path)),
        "count": len(hits),
        "recycled": recycled,
        "failed": failed,
        "total_bytes": total_bytes,
        "total_str": format_size(total_bytes),
        "hits": hits,
    }
