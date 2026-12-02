"""Accelerated large-file discovery.

Two engines, zero third-party dependencies:

* Everything (voidtools) MFT index via its ``es.exe`` command-line IPC, and
* a multi-threaded ``os.scandir`` fallback that never follows junctions.

The module is intentionally import-safe on non-Windows hosts: a missing
Everything installation simply makes the fast path return ``None``.
"""

from __future__ import annotations

import concurrent.futures
import heapq
import os
import re
import shutil
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

from .system import (
    SYSTEM_EXCLUDED_DIRS,
    format_size,
    get_fixed_drives,
    is_junction_or_reparse,
    is_offline_cloud_file,
)

# Dev/project trees are noise for a "largest files" radar and are expensive to walk.
SKIP_SCAN_DIRS = {"node_modules", ".git", ".svn", ".hg"}

_EVERYTHING_PATHS = (
    r"D:\everything\es.exe",
    r"C:\Program Files\Everything\es.exe",
    r"C:\Program Files (x86)\Everything\es.exe",
)


def find_everything_cli() -> Optional[str]:
    """Silently locate Everything's ``es.exe`` CLI, or return ``None``."""
    found = shutil.which("es")
    if found:
        return found
    for candidate in _EVERYTHING_PATHS:
        if os.path.isfile(candidate):
            return candidate
    return None


def _no_window_kwargs() -> Dict[str, Any]:
    """Never flash a console window when spawned from the GUI."""
    if os.name == "nt":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    return {}


def _normalize_drive(drive: str) -> Optional[str]:
    """Return an ``es.exe`` path: filter for a drive letter or existing folder."""
    raw = str(drive).strip()
    if not raw:
        return None
    if os.path.isdir(raw):
        return raw.rstrip("\\/")
    letter = raw.rstrip("\\/").rstrip(":")
    if len(letter) == 1 and letter.isalpha():
        return letter.upper() + ":\\"
    return None


def _make_items(lines: List[str], min_bytes: int, top_n: int) -> Tuple[List[Dict[str, Any]], int]:
    """Parse ``es.exe`` output (with or without ``-size``) into radar rows."""
    from .radar import categorize_file  # lazy: avoids a module-level import cycle

    items: List[Dict[str, Any]] = []
    seen: set = set()
    for raw in lines:
        # `-size` prints " 6,599,651,328 C:\hiberfil.sys"; bare searches print
        # only the path. Accept both so the IPC result never gets mis-parsed.
        match = re.match(r"^\s*([\d,]+)\s+(\S.*)$", raw)
        if match and (":" in match.group(2) or "\\" in match.group(2)):
            path = match.group(2).strip().strip('"')
            try:
                size = int(match.group(1).replace(",", ""))
            except ValueError:
                continue
        else:
            path = raw.strip().strip('"')
            try:
                size = os.path.getsize(path)
            except OSError:
                continue
        if not path or path in seen:
            continue
        seen.add(path)
        if size < min_bytes:
            continue
        items.append(
            {
                "path": path,
                "size_bytes": size,
                "size_str": format_size(size),
                "category": categorize_file(os.path.basename(path)),
            }
        )

    items.sort(key=lambda x: x["size_bytes"], reverse=True)
    return items[:top_n], len(seen)


def scan_large_files_everything(
    drives: Optional[List[str]],
    min_size_mb: float,
    top_n: int,
    timeout: float = 6,
) -> Optional[Dict[str, Any]]:
    """Query Everything's MFT index for the largest files.

    Returns ``None`` (never raises) when ``es.exe`` is absent, the service is
    not running, the IPC errors, or the deadline is exceeded.
    """
    started = time.perf_counter()
    cli = find_everything_cli()
    if not cli:
        return None

    top_n = max(0, int(top_n))
    if top_n == 0:
        return None
    min_bytes = int(float(min_size_mb) * 1024 * 1024)
    min_mb_str = f"{float(min_size_mb):g}mb"

    target_drives = list(drives) if drives else get_fixed_drives()
    normalized = [p for p in (_normalize_drive(d) for d in target_drives) if p]
    scopes: List[List[str]] = [[p if p.endswith("\\") else p + "\\"] for p in normalized] if normalized else [[]]

    deadline = time.monotonic() + max(0.1, float(timeout))
    all_paths: List[str] = []
    for scope in scopes:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        cmd = [cli, "-size", "-sort-size-descending", "-n", str(top_n), f"size:>{min_mb_str}", *scope]
        try:
            proc = subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                errors="replace",
                timeout=max(0.1, remaining),
                **_no_window_kwargs(),
            )
        except Exception:
            return None
        if proc.returncode != 0:
            return None
        all_paths.extend((proc.stdout or "").splitlines())

    items, _ = _make_items(all_paths, min_bytes, top_n)
    total_bytes = sum(i["size_bytes"] for i in items)
    return {
        "engine": "everything_mft",
        "elapsed_sec": round(time.perf_counter() - started, 3),
        "scanned_files": len(all_paths),
        "count": len(items),
        "total_bytes": total_bytes,
        "total_str": format_size(total_bytes),
        "items": items,
    }


def scan_large_files_parallel(
    drives: Optional[List[str]] = None,
    min_size_mb: float = 500.0,
    top_n: int = 30,
    workers: Optional[int] = None,
) -> Dict[str, Any]:
    """Threaded ``os.scandir`` fallback: split top-level folders across workers."""
    started = time.perf_counter()

    target_drives = list(drives) if drives else get_fixed_drives()
    min_bytes = int(float(min_size_mb) * 1024 * 1024)
    top_n = max(0, int(top_n))
    max_workers = workers or min(16, (os.cpu_count() or 4) * 2)

    from .radar import categorize_file  # lazy: avoids a module-level import cycle

    def _scan_branch(branch_root: str) -> Tuple[List[Tuple[int, str]], int]:
        local_heap: List[Tuple[int, str]] = []
        local_count = 0
        stack = [branch_root]
        while stack:
            cur = stack.pop()
            try:
                with os.scandir(cur) as entries:
                    for entry in entries:
                        try:
                            if is_junction_or_reparse(entry) or is_offline_cloud_file(entry):
                                continue
                            if entry.is_dir(follow_symlinks=False):
                                low = entry.name.lower()
                                if low in SYSTEM_EXCLUDED_DIRS or low in SKIP_SCAN_DIRS:
                                    continue
                                stack.append(entry.path)
                            elif entry.is_file(follow_symlinks=False):
                                local_count += 1
                                size = entry.stat(follow_symlinks=False).st_size
                                if size >= min_bytes and (
                                    len(local_heap) < top_n or size > local_heap[0][0]
                                ):
                                    if len(local_heap) < top_n:
                                        heapq.heappush(local_heap, (size, entry.path))
                                    else:
                                        heapq.heapreplace(local_heap, (size, entry.path))
                        except Exception:
                            continue
            except Exception:
                continue
        return local_heap, local_count

    heap: List[Tuple[int, str]] = []
    scanned_files = 0
    branches: List[str] = []

    for drive in target_drives:
        root = drive if os.path.isdir(drive) else f"{str(drive).strip().upper().rstrip(':')}:\\"
        if not os.path.isdir(root):
            continue
        try:
            with os.scandir(root) as entries:
                for entry in entries:
                    try:
                        if is_junction_or_reparse(entry) or is_offline_cloud_file(entry):
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            low = entry.name.lower()
                            if low not in SYSTEM_EXCLUDED_DIRS and low not in SKIP_SCAN_DIRS:
                                branches.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            scanned_files += 1
                            size = entry.stat(follow_symlinks=False).st_size
                            if size >= min_bytes and (
                                len(heap) < top_n or size > heap[0][0]
                            ):
                                if len(heap) < top_n:
                                    heapq.heappush(heap, (size, entry.path))
                                else:
                                    heapq.heapreplace(heap, (size, entry.path))
                    except Exception:
                        continue
        except Exception:
            continue

    if branches and top_n:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
            for sub_heap, sub_count in pool.map(_scan_branch, branches):
                scanned_files += sub_count
                for item in sub_heap:
                    if len(heap) < top_n:
                        heapq.heappush(heap, item)
                    elif item[0] > heap[0][0]:
                        heapq.heapreplace(heap, item)

    top_items = sorted(heap, key=lambda x: x[0], reverse=True)
    rows = [
        {
            "path": path,
            "size_bytes": size,
            "size_str": format_size(size),
            "category": categorize_file(os.path.basename(path)),
        }
        for size, path in top_items
    ]
    total_bytes = sum(row["size_bytes"] for row in rows)
    return {
        "engine": "parallel_scandir",
        "elapsed_sec": round(time.perf_counter() - started, 3),
        "drives": target_drives,
        "min_size_mb": min_size_mb,
        "scanned_files": scanned_files,
        "count": len(rows),
        "total_bytes": total_bytes,
        "total_str": format_size(total_bytes),
        "items": rows,
    }
