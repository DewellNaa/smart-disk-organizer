"""3-stage fast duplicate file finder (inspired by Czkawka): size -> partial hash -> full BLAKE2b."""

from __future__ import annotations

import hashlib
import os
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List

from ..config import is_whitelisted, load_whitelist
from .external_engines import czkawka_duplicates
from .system import (
    SYSTEM_EXCLUDED_DIRS,
    format_size,
    is_junction_or_reparse,
    is_offline_cloud_file,
)

PARTIAL_CHUNK_BYTES = 4096
FULL_CHUNK_BYTES = 1024 * 1024


def _partial_hash(path: str, size: int) -> str:
    """Hash first 4KB + last 4KB of a file for ultra-fast pre-filtering."""
    h = hashlib.blake2b(digest_size=16)
    with open(path, "rb") as f:
        h.update(f.read(PARTIAL_CHUNK_BYTES))
        if size > PARTIAL_CHUNK_BYTES * 2:
            f.seek(-PARTIAL_CHUNK_BYTES, os.SEEK_END)
            h.update(f.read(PARTIAL_CHUNK_BYTES))
    return h.hexdigest()


def _full_hash(path: str) -> str:
    h = hashlib.blake2b(digest_size=32)
    with open(path, "rb") as f:
        while True:
            chunk = f.read(FULL_CHUNK_BYTES)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def find_duplicates(
    root_path: str | Path,
    min_size_mb: float = 10.0,
    max_groups: int = 50,
) -> Dict[str, Any]:
    """Find exact duplicates. Uses Czkawka's Rust engine when available,
    otherwise falls back to the built-in 3-stage pure-Python bucketer."""
    abs_root = os.path.abspath(str(root_path))
    if not os.path.isdir(abs_root):
        return {"ok": False, "error": f"Directory not found: {abs_root}"}

    wl = load_whitelist()
    min_bytes = int(min_size_mb * 1024 * 1024)

    # Fast path: Czkawka (Rust, multi-threaded, cached hashes, zero false positives).
    external = czkawka_duplicates(abs_root, min_bytes, max_groups=max_groups, whitelist=wl)
    if external is not None:
        return external

    # Stage 1: Group by exact file size
    size_buckets: Dict[int, List[str]] = defaultdict(list)
    scanned_files = 0

    def _walk(current: str) -> None:
        nonlocal scanned_files
        try:
            with os.scandir(current) as it:
                for entry in it:
                    try:
                        if is_junction_or_reparse(entry) or is_offline_cloud_file(entry):
                            continue
                        if is_whitelisted(entry.path, wl):
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            if entry.name.lower() in SYSTEM_EXCLUDED_DIRS or entry.name == ".git":
                                continue
                            _walk(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            scanned_files += 1
                            sz = entry.stat(follow_symlinks=False).st_size
                            if sz >= min_bytes:
                                size_buckets[sz].append(entry.path)
                    except Exception:
                        pass
        except Exception:
            pass

    _walk(abs_root)

    # Stage 2: Partial hash (head + tail 4KB) for colliding sizes
    partial_buckets: Dict[tuple[int, str], List[str]] = defaultdict(list)
    for sz, paths in size_buckets.items():
        if len(paths) < 2:
            continue
        for p in paths:
            try:
                partial_buckets[(sz, _partial_hash(p, sz))].append(p)
            except Exception:
                pass

    # Stage 3: Full BLAKE2b hash for colliding partial hashes
    full_buckets: Dict[tuple[int, str], List[str]] = defaultdict(list)
    for (sz, _), paths in partial_buckets.items():
        if len(paths) < 2:
            continue
        for p in paths:
            try:
                full_buckets[(sz, _full_hash(p))].append(p)
            except Exception:
                pass

    groups: List[Dict[str, Any]] = []
    for (sz, digest), paths in full_buckets.items():
        if len(paths) < 2:
            continue
        sorted_paths = sorted(paths)
        wasted = sz * (len(sorted_paths) - 1)
        groups.append(
            {
                "blake2b": digest[:16],
                "file_size_bytes": sz,
                "file_size_str": format_size(sz),
                "wasted_bytes": wasted,
                "wasted_str": format_size(wasted),
                "copies": len(sorted_paths),
                "files": sorted_paths,
            }
        )

    groups.sort(key=lambda g: g["wasted_bytes"], reverse=True)
    trimmed = groups[:max_groups]
    total_wasted = sum(g["wasted_bytes"] for g in groups)

    return {
        "ok": True,
        "root": abs_root,
        "engine": "python",
        "engine_detail": "Built-in 3-stage BLAKE2b (single-threaded)",
        "min_size_mb": min_size_mb,
        "scanned_files": scanned_files,
        "group_count": len(groups),
        "total_wasted_bytes": total_wasted,
        "total_wasted_str": format_size(total_wasted),
        "groups": trimmed,
    }
