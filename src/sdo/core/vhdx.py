"""WSL2 & Docker Desktop VHDX physical space compaction (Windows)."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from .system import (
    DiskReconciliation,
    append_history,
    format_size,
    is_admin,
    run_cmd,
)


def discover_vhdx_files(extra_paths: Optional[List[str]] = None) -> List[Dict[str, Any]]:
    """Discover WSL2 and Docker Desktop ext4.vhdx / docker_data.vhdx virtual disks."""
    roots = [
        os.path.expandvars(r"%LOCALAPPDATA%\Packages"),
        os.path.expandvars(r"%LOCALAPPDATA%\Docker"),
        os.path.expandvars(r"%LOCALAPPDATA%\wsl"),
    ]
    if extra_paths:
        roots.extend(os.path.abspath(p) for p in extra_paths)

    seen: set[str] = set()
    hits: List[Dict[str, Any]] = []

    for base in roots:
        if not os.path.isdir(base):
            continue
        for r, _, files in os.walk(base):
            for f in files:
                if not f.lower().endswith(".vhdx"):
                    continue
                fp = os.path.abspath(os.path.join(r, f))
                norm = os.path.normcase(fp)
                if norm in seen:
                    continue
                seen.add(norm)
                try:
                    sz = os.path.getsize(fp)
                except Exception:
                    sz = 0
                kind = "Docker" if "docker" in norm else "WSL2/VM"
                hits.append(
                    {
                        "path": fp,
                        "kind": kind,
                        "size_bytes": sz,
                        "size_str": format_size(sz),
                    }
                )

    hits.sort(key=lambda x: x["size_bytes"], reverse=True)
    return hits


def build_diskpart_script(vhdx_path: str) -> str:
    escaped = os.path.abspath(vhdx_path)
    return (
        f'select vdisk file="{escaped}"\n'
        "attach vdisk readonly\n"
        "compact vdisk\n"
        "detach vdisk\n"
        "exit\n"
    )


def compact_vhdx(
    vhdx_path: Optional[str | Path] = None,
    execute: bool = False,
    shutdown_wsl: bool = True,
) -> Dict[str, Any]:
    """Discover or compact WSL2/Docker VHDX images safely via Optimize-VHD or diskpart."""
    if not vhdx_path:
        hits = discover_vhdx_files()
        total = sum(h["size_bytes"] for h in hits)
        return {
            "ok": True,
            "mode": "discover",
            "count": len(hits),
            "total_bytes": total,
            "total_str": format_size(total),
            "vhdx_files": hits,
        }

    abs_path = os.path.abspath(str(vhdx_path))
    if not os.path.isfile(abs_path) or not abs_path.lower().endswith(".vhdx"):
        return {"ok": False, "error": f"Valid .vhdx file not found: {abs_path}"}

    before_size = os.path.getsize(abs_path)
    script_preview = build_diskpart_script(abs_path)

    if not execute:
        return {
            "ok": True,
            "dry_run": True,
            "path": abs_path,
            "size_bytes": before_size,
            "size_str": format_size(before_size),
            "shutdown_wsl": shutdown_wsl,
            "diskpart_script": script_preview,
        }

    if not is_admin():
        return {
            "ok": False,
            "error": "Administrator privileges required to compact VHDX via diskpart / Optimize-VHD.",
        }

    drive = os.path.splitdrive(abs_path)[0].rstrip(":") or "C"
    with DiskReconciliation(f"Compact VHDX ({os.path.basename(abs_path)})", drive):
        if shutdown_wsl:
            run_cmd(["wsl", "--shutdown"], timeout=30)

        # Prefer Hyper-V Optimize-VHD if available; otherwise fall back to built-in diskpart
        ps_check = "if (Get-Command Optimize-VHD -ErrorAction SilentlyContinue) { 'YES' } else { 'NO' }"
        chk_out, _, _ = run_cmd(["powershell", "-NoProfile", "-Command", ps_check], timeout=10)

        if chk_out.strip() == "YES":
            method = "Optimize-VHD"
            escaped_ps = abs_path.replace("'", "''")
            out, err, code = run_cmd(
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    f"Optimize-VHD -Path '{escaped_ps}' -Mode Full",
                ],
                timeout=1800,
            )
        else:
            method = "diskpart"
            with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as tf:
                tf.write(script_preview)
                script_file = tf.name
            try:
                out, err, code = run_cmd(["diskpart", "/s", script_file], timeout=1800)
            finally:
                try:
                    os.remove(script_file)
                except Exception:
                    pass

    after_size = os.path.getsize(abs_path) if os.path.exists(abs_path) else before_size
    saved = max(0, before_size - after_size)
    append_history(
        "compact_vhdx",
        f"Compacted {os.path.basename(abs_path)} via {method} (saved {format_size(saved)})",
        {
            "path": abs_path,
            "method": method,
            "before_bytes": before_size,
            "after_bytes": after_size,
            "saved_bytes": saved,
        },
    )
    return {
        "ok": code == 0,
        "dry_run": False,
        "method": method,
        "path": abs_path,
        "before_bytes": before_size,
        "after_bytes": after_size,
        "saved_bytes": saved,
        "saved_str": format_size(saved),
        "output_tail": (out or err).splitlines()[-8:],
    }
