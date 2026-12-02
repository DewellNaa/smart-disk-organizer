"""Large-file radar scanner and leftover installer hunter."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from ..config import is_whitelisted, load_whitelist
from .external_engines import everything_large_files
from .fast_scan import scan_large_files_everything, scan_large_files_parallel
from .recycler import safe_recycle
from .system import (
    DiskReconciliation,
    format_size,
    get_fixed_drives,
    is_junction_or_reparse,
)

INSTALLER_EXTS: Set[str] = {".exe", ".msi", ".msix", ".msixbundle", ".iso", ".img", ".dmg", ".pkg"}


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
    """Scan fixed drives for the largest files.

    Uses Everything's MFT index when available (entirely in-process IPC), and
    transparently falls back to a parallel ``os.scandir`` walk otherwise.
    Cloud placeholders and reparse points are skipped in both engines.
    """
    started = time.perf_counter()
    target_drives = drives or get_fixed_drives()

    # Preferred: JSON-parsed Everything engine (stable typed size/path fields).
    result = everything_large_files(target_drives, int(min_size_mb * 1024 * 1024), top_n)
    if result is None:
        # Legacy text-parser Everything path, then pure-Python fallback.
        result = scan_large_files_everything(target_drives, min_size_mb, top_n)
    if result is None:
        result = scan_large_files_parallel(
            drives=target_drives,
            min_size_mb=min_size_mb,
            top_n=top_n,
            workers=workers,
        )

    # Keep the historic schema intact, adding engine diagnostics on top of it.
    result.setdefault("drives", target_drives)
    result.setdefault("min_size_mb", min_size_mb)
    result.setdefault("engine", "parallel_scandir")
    result.setdefault("elapsed_sec", round(time.perf_counter() - started, 3))
    return result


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
