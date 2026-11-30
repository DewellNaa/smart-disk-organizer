"""AppData & large directory cross-drive relocation with NTFS Junction preservation."""

from __future__ import annotations

import datetime
import json
import os
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

from .system import (
    DiskReconciliation,
    append_history,
    create_junction,
    format_size,
    get_dir_size,
    get_largest_non_system_drive,
    get_ledger_dir,
    has_denied_descendant,
    has_nested_pnpm_junctions,
    is_junction_or_reparse,
)


def scan_appdata(min_size_mb: float = 300.0) -> List[Dict[str, Any]]:
    """Scan AppData\\Local and AppData\\Roaming for bloated directories and Junction status."""
    min_bytes = int(min_size_mb * 1024 * 1024)
    roots = [
        ("Local", os.path.expandvars("%LOCALAPPDATA%")),
        ("Roaming", os.path.expandvars("%APPDATA%")),
    ]
    results: List[Dict[str, Any]] = []
    for scope, base in roots:
        if not os.path.isdir(base):
            continue
        try:
            for entry in os.scandir(base):
                if not entry.is_dir(follow_symlinks=False):
                    continue
                linked = is_junction_or_reparse(entry)
                if linked:
                    results.append(
                        {
                            "scope": scope,
                            "name": entry.name,
                            "path": entry.path,
                            "size_bytes": 0,
                            "size_str": "LINKED",
                            "is_junction": True,
                        }
                    )
                    continue
                sz = get_dir_size(entry.path)
                if sz >= min_bytes:
                    results.append(
                        {
                            "scope": scope,
                            "name": entry.name,
                            "path": entry.path,
                            "size_bytes": sz,
                            "size_str": format_size(sz),
                            "is_junction": False,
                        }
                    )
        except Exception:
            pass

    results.sort(key=lambda x: (not x["is_junction"], x["size_bytes"]), reverse=True)
    return results


def relocate_directory(
    src_path: str | Path,
    dst_root: Optional[str | Path] = None,
    dry_run: bool = True,
    allow_pnpm: bool = False,
) -> Dict[str, Any]:
    """Relocate a large directory to another drive and create an in-place NTFS Junction."""
    abs_src = os.path.abspath(str(src_path))
    if not os.path.isdir(abs_src):
        return {"ok": False, "error": f"Source directory not found: {abs_src}"}

    if is_junction_or_reparse(abs_src):
        return {"ok": False, "error": f"Source is already a Junction/symlink: {abs_src}"}

    has_vhd, vhd_path = has_denied_descendant(abs_src)
    if has_vhd:
        return {"ok": False, "error": f"Safety block: contains virtual disk image ({vhd_path})"}

    if not allow_pnpm and has_nested_pnpm_junctions(abs_src):
        return {
            "ok": False,
            "error": (
                "Safety block: directory contains nested .pnpm junction trees which may break "
                "if bulk-moved. Pass --allow-pnpm only if you understand the risk."
            ),
        }

    if dst_root is None:
        target_drive = get_largest_non_system_drive()
        if not target_drive:
            return {"ok": False, "error": "No non-system fixed drive found; specify --dst-root explicitly."}
        dst_root = f"{target_drive}:\\00_System_Relocated\\AppData_Relocated"

    folder_name = os.path.basename(abs_src)
    parent_name = os.path.basename(os.path.dirname(abs_src))
    target_dir = os.path.abspath(os.path.join(str(dst_root), parent_name, folder_name))

    if os.path.exists(target_dir):
        return {
            "ok": False,
            "error": f"Destination already exists (possible leftover duplicate from prior update): {target_dir}",
        }

    sz = get_dir_size(abs_src)
    plan = {
        "ok": True,
        "dry_run": dry_run,
        "src": abs_src,
        "dst": target_dir,
        "size_bytes": sz,
        "size_str": format_size(sz),
    }
    if dry_run:
        return plan

    src_drive = os.path.splitdrive(abs_src)[0].rstrip(":") or "C"
    with DiskReconciliation(f"Relocate {folder_name}", src_drive):
        os.makedirs(os.path.dirname(target_dir), exist_ok=True)
        shutil.move(abs_src, target_dir)
        ok_j, msg = create_junction(abs_src, target_dir)
        if not ok_j:
            shutil.move(target_dir, abs_src)
            return {"ok": False, "error": f"Junction failed ({msg}); rolled back cleanly."}

    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    ledger_path = get_ledger_dir() / f"relocate_ledger_{ts}.json"
    ledger_data = {
        "version": "2.0",
        "timestamp": datetime.datetime.now().isoformat(timespec="seconds"),
        "records": [
            {"status": "ok", "category": "relocate", "src": abs_src, "dst": target_dir, "junction_created": True}
        ],
    }
    ledger_path.write_text(json.dumps(ledger_data, indent=2, ensure_ascii=False), encoding="utf-8")
    append_history(
        "relocate",
        f"Relocated {folder_name} ({format_size(sz)}) -> {target_dir}",
        {"src": abs_src, "dst": target_dir, "ledger": str(ledger_path)},
    )
    plan["ledger_path"] = str(ledger_path)
    return plan
