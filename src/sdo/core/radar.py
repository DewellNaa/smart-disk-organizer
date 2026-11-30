"""Large-file radar scanner and leftover installer hunter."""

from __future__ import annotations

import concurrent.futures
import heapq
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from ..config import is_whitelisted, load_whitelist
from .recycler import safe_recycle
from .system import (
    DiskReconciliation,
    SYSTEM_EXCLUDED_DIRS,
    format_size,
    get_fixed_drives,
    is_junction_or_reparse,
    is_offline_cloud_file,
)

INSTALLER_EXTS: Set[str] = {".exe", ".msi", ".msix", ".msixbundle", ".iso", ".img", ".dmg", ".pkg"}
SKIP_RADAR_DIRS: Set[str] = {"node_modules", ".git", ".svn", ".hg"}


def categorize_file(name: str) -> str:
    lower = name.lower()
    ext = os.path.splitext(lower)[1]
    if ext in {".vhdx", ".vmdk", ".qcow2", ".vdi"}:
        return "VirtualDisk"
    if ext in {".iso", ".img", ".exe", ".msi", ".msix", ".zip", ".rar", ".7z", ".tar", ".gz"}:
        return "Installer/Archive"
    if ext in {".mp4", ".mkv", ".mov", ".avi", ".flv", ".wmv", ".webm", ".wav"}:
        return "Media"
    if ext in {".dmp", ".log", ".etl", ".evtx"}:
        return "Dump/Log"
    if ext in {".safetensors", ".bin", ".ckpt", ".pt", ".pth", ".onnx", ".gguf"}:
        return "AI-Model"
    if ext in {".mdf", ".ldf", ".sqlite", ".db", ".bak"}:
        return "Database"
    return "Other"


def scan_radar(
    drives: Optional[List[str]] = None,
    min_size_mb: float = 500.0,
    top_n: int = 30,
    workers: Optional[int] = None,
) -> Dict[str, Any]:
    """Scan fixed drives concurrently for the largest files (skipping cloud placeholders & junctions)."""
    target_drives = drives or get_fixed_drives()
    min_bytes = int(min_size_mb * 1024 * 1024)
    max_workers = workers or min(16, (os.cpu_count() or 4) * 2)

    def _scan_branch(branch_root: str) -> tuple[List[tuple[int, str]], int]:
        local_heap: List[tuple[int, str]] = []
        local_count = 0
        stack = [branch_root]
        while stack:
            cur = stack.pop()
            try:
                with os.scandir(cur) as it:
                    for entry in it:
                        try:
                            if is_junction_or_reparse(entry) or is_offline_cloud_file(entry):
                                continue
                            if entry.is_dir(follow_symlinks=False):
                                low = entry.name.lower()
                                if low in SYSTEM_EXCLUDED_DIRS or low in SKIP_RADAR_DIRS:
                                    continue
                                stack.append(entry.path)
                            elif entry.is_file(follow_symlinks=False):
                                local_count += 1
                                sz = entry.stat(follow_symlinks=False).st_size
                                if sz >= min_bytes:
                                    if len(local_heap) < top_n:
                                        heapq.heappush(local_heap, (sz, entry.path))
                                    elif sz > local_heap[0][0]:
                                        heapq.heapreplace(local_heap, (sz, entry.path))
                        except Exception:
                            pass
            except Exception:
                pass
        return local_heap, local_count

    heap: List[tuple[int, str]] = []
    scanned_files = 0
    branches: List[str] = []

    for d in target_drives:
        root = d if os.path.isdir(d) else f"{d.strip().upper().rstrip(':')}:\\"
        if not os.path.isdir(root):
            continue
        try:
            with os.scandir(root) as it:
                for entry in it:
                    try:
                        if is_junction_or_reparse(entry) or is_offline_cloud_file(entry):
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            low = entry.name.lower()
                            if low not in SYSTEM_EXCLUDED_DIRS and low not in SKIP_RADAR_DIRS:
                                branches.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            scanned_files += 1
                            sz = entry.stat(follow_symlinks=False).st_size
                            if sz >= min_bytes:
                                if len(heap) < top_n:
                                    heapq.heappush(heap, (sz, entry.path))
                                elif sz > heap[0][0]:
                                    heapq.heapreplace(heap, (sz, entry.path))
                    except Exception:
                        pass
        except Exception:
            pass

    if branches:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
            for sub_heap, sub_cnt in pool.map(_scan_branch, branches):
                scanned_files += sub_cnt
                for item in sub_heap:
                    if len(heap) < top_n:
                        heapq.heappush(heap, item)
                    elif item[0] > heap[0][0]:
                        heapq.heapreplace(heap, item)

    top_items = sorted(heap, key=lambda x: x[0], reverse=True)
    rows = [
        {
            "size_bytes": sz,
            "size_str": format_size(sz),
            "category": categorize_file(os.path.basename(p)),
            "path": p,
        }
        for sz, p in top_items
    ]
    return {
        "drives": target_drives,
        "min_size_mb": min_size_mb,
        "scanned_files": scanned_files,
        "count": len(rows),
        "total_bytes": sum(r["size_bytes"] for r in rows),
        "total_str": format_size(sum(r["size_bytes"] for r in rows)),
        "items": rows,
    }


def scan_installers(
    paths: Optional[List[str]] = None,
    min_size_mb: float = 5.0,
    min_age_days: int = 0,
    execute: bool = False,
) -> Dict[str, Any]:
    """Find (and optionally recycle) leftover installer binaries in Downloads/Desktop or custom paths."""
    if not paths:
        defaults = [
            os.path.expandvars(r"%USERPROFILE%\Downloads"),
            os.path.expandvars(r"%USERPROFILE%\Desktop"),
        ]
        search_paths = [p for p in defaults if os.path.isdir(p)]
    else:
        search_paths = [os.path.abspath(p) for p in paths if os.path.isdir(p)]

    wl = load_whitelist()
    min_bytes = int(min_size_mb * 1024 * 1024)
    now_ts = time.time()
    hits: List[Dict[str, Any]] = []

    for base in search_paths:
        for root, dirs, files in os.walk(base):
            dirs[:] = [
                d
                for d in dirs
                if not is_junction_or_reparse(os.path.join(root, d))
                and not is_whitelisted(os.path.join(root, d), wl)
            ]
            for f in files:
                ext = os.path.splitext(f.lower())[1]
                if ext not in INSTALLER_EXTS:
                    continue
                fp = os.path.join(root, f)
                if is_whitelisted(fp, wl):
                    continue
                try:
                    st = os.stat(fp)
                    age_days = (now_ts - st.st_mtime) / 86400.0
                    if st.st_size >= min_bytes and age_days >= min_age_days:
                        hits.append(
                            {
                                "name": f,
                                "path": fp,
                                "ext": ext,
                                "size_bytes": st.st_size,
                                "size_str": format_size(st.st_size),
                                "age_days": round(age_days, 1),
                            }
                        )
                except Exception:
                    pass

    hits.sort(key=lambda x: x["size_bytes"], reverse=True)
    total_bytes = sum(h["size_bytes"] for h in hits)

    if execute and hits:
        drive = os.path.splitdrive(search_paths[0])[0].rstrip(":") or "C"
        with DiskReconciliation("Leftover Installers Cleanup", drive):
            for h in hits:
                res = safe_recycle(h["path"], reason=f"Leftover installer ({h['age_days']}d old)", write_memo=False)
                h["recycled"] = res.get("ok", False)

    return {
        "dry_run": not execute,
        "paths": search_paths,
        "count": len(hits),
        "total_bytes": total_bytes,
        "total_str": format_size(total_bytes),
        "hits": hits,
    }
