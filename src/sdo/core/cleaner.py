"""Developer/AI cache scanner & cleaner, browser old-version cleanup, and DISM."""

from __future__ import annotations

import glob
import os
import re
import subprocess
from typing import Any, Dict, List

from ..config import is_whitelisted, load_whitelist
from .diagnose import WINSXS_RECOMMEND_THRESHOLD_GB
from .recycler import safe_recycle
from .system import (
    DiskReconciliation,
    format_size,
    get_dir_size,
    is_admin,
    run_cmd,
)

DEV_CACHE_SPECS: List[Dict[str, str]] = [
    {"id": "uv", "name": "Python uv cache", "path": r"%LOCALAPPDATA%\uv\cache", "ecosystem": "Python"},
    {"id": "pip", "name": "Python pip cache", "path": r"%LOCALAPPDATA%\pip\Cache", "ecosystem": "Python"},
    {"id": "npm", "name": "Node npm-cache", "path": r"%LOCALAPPDATA%\npm-cache", "ecosystem": "Node/JS"},
    {"id": "pnpm", "name": "Node pnpm store", "path": r"%LOCALAPPDATA%\pnpm-store", "ecosystem": "Node/JS"},
    {"id": "yarn", "name": "Node Yarn cache", "path": r"%LOCALAPPDATA%\Yarn\Cache", "ecosystem": "Node/JS"},
    {"id": "bun", "name": "Bun install cache", "path": r"%USERPROFILE%\.bun\install\cache", "ecosystem": "Node/JS"},
    {"id": "cargo", "name": "Rust Cargo registry cache", "path": r"%USERPROFILE%\.cargo\registry\cache", "ecosystem": "Rust"},
    {"id": "go", "name": "Go build cache", "path": r"%LOCALAPPDATA%\go-build", "ecosystem": "Go"},
    {"id": "gradle", "name": "Gradle caches", "path": r"%USERPROFILE%\.gradle\caches", "ecosystem": "Java"},
    {"id": "huggingface", "name": "HuggingFace Hub models", "path": r"%USERPROFILE%\.cache\huggingface\hub", "ecosystem": "AI/ML"},
    {"id": "torch", "name": "PyTorch Hub cache", "path": r"%USERPROFILE%\.cache\torch", "ecosystem": "AI/ML"},
    {"id": "ollama", "name": "Ollama local models", "path": r"%USERPROFILE%\.ollama\models", "ecosystem": "AI/ML"},
    {"id": "nvidia_gl", "name": "NVIDIA Shader Cache", "path": r"%LOCALAPPDATA%\NVIDIA\GLCache", "ecosystem": "GPU"},
    {"id": "amd_dx", "name": "AMD DX Shader Cache", "path": r"%LOCALAPPDATA%\AMD\DxCache", "ecosystem": "GPU"},
    {"id": "user_temp", "name": "Windows User Temp", "path": r"%TEMP%", "ecosystem": "System"},
]


def _has_running_uv_process() -> bool:
    """Detect active uv/uvx processes (e.g. MCP servers) that would block `uv cache clean`."""
    out, _, code = run_cmd(["tasklist", "/FI", "IMAGENAME eq uv.exe", "/NH"], timeout=5)
    if code == 0 and "uv.exe" in out.lower():
        return True
    out2, _, code2 = run_cmd(["tasklist", "/FI", "IMAGENAME eq uvx.exe", "/NH"], timeout=5)
    return code2 == 0 and "uvx.exe" in out2.lower()


def scan_dev_caches() -> List[Dict[str, Any]]:
    wl = load_whitelist()
    items: List[Dict[str, Any]] = []
    for spec in DEV_CACHE_SPECS:
        expanded = os.path.expandvars(spec["path"])
        if not os.path.exists(expanded):
            continue
        sz = get_dir_size(expanded)
        if sz <= 0:
            continue
        items.append(
            {
                "id": spec["id"],
                "name": spec["name"],
                "ecosystem": spec["ecosystem"],
                "path": expanded,
                "size_bytes": sz,
                "size_str": format_size(sz),
                "whitelisted": is_whitelisted(expanded, wl),
            }
        )

    # Dynamic Electron *-updater caches in %LOCALAPPDATA%
    local_app = os.path.expandvars("%LOCALAPPDATA%")
    for pattern in ("*-updater", "@*-updater"):
        for match in glob.glob(os.path.join(local_app, pattern)):
            if not os.path.isdir(match):
                continue
            sz = get_dir_size(match)
            if sz > 5 * 1024 * 1024:
                items.append(
                    {
                        "id": "electron_updater",
                        "name": f"Electron updater ({os.path.basename(match)})",
                        "ecosystem": "Apps",
                        "path": match,
                        "size_bytes": sz,
                        "size_str": format_size(sz),
                        "whitelisted": is_whitelisted(match, wl),
                    }
                )

    items.sort(key=lambda x: x["size_bytes"], reverse=True)
    return items


def clean_dev_caches(dry_run: bool = True, include_ai_models: bool = False) -> Dict[str, Any]:
    """Safely clean developer/temp/updater caches. AI model weights are never auto-deleted unless opted in."""
    wl = load_whitelist()
    scanned = scan_dev_caches()
    safe_ids = {"uv", "pip", "npm", "yarn", "bun", "electron_updater", "user_temp"}
    if include_ai_models:
        safe_ids.update({"huggingface", "torch"})

    targets = [x for x in scanned if x["id"] in safe_ids and not x["whitelisted"]]
    total_est = sum(x["size_bytes"] for x in targets)

    actions: List[Dict[str, Any]] = []
    if dry_run:
        return {
            "dry_run": True,
            "estimated_bytes": total_est,
            "estimated_str": format_size(total_est),
            "targets": targets,
        }

    with DiskReconciliation("Developer & Temp Cache Cleanup", "C"):
        for item in targets:
            cid = item["id"]
            path = item["path"]
            if cid == "uv":
                if _has_running_uv_process():
                    # Lock-safe fallback: only recycle unlocked entries inside archive-v0
                    archive_dir = os.path.join(path, "archive-v0")
                    recycled_count = 0
                    if os.path.isdir(archive_dir):
                        for child in os.listdir(archive_dir):
                            cp = os.path.join(archive_dir, child)
                            if not is_whitelisted(cp, wl):
                                res = safe_recycle(cp, reason="uv active-lock fallback cleanup", write_memo=False)
                                if res.get("ok"):
                                    recycled_count += 1
                    actions.append(
                        {
                            "id": "uv",
                            "mode": "lock-safe-fallback",
                            "detail": f"Active uv/uvx process detected; skipped `uv cache clean` and recycled {recycled_count} unlocked archive entries.",
                        }
                    )
                else:
                    _, err, code = run_cmd(["uv", "cache", "clean"], timeout=120)
                    actions.append({"id": "uv", "mode": "uv cache clean", "ok": code == 0, "detail": err or "OK"})
            elif cid == "npm":
                _, err, code = run_cmd(["cmd", "/c", "npm", "cache", "clean", "--force"], timeout=120)
                actions.append({"id": "npm", "mode": "npm cache clean", "ok": code == 0, "detail": err or "OK"})
            elif cid == "pip":
                _, err, code = run_cmd(["pip", "cache", "purge"], timeout=120)
                actions.append({"id": "pip", "mode": "pip cache purge", "ok": code == 0, "detail": err or "OK"})
            elif cid == "user_temp":
                recycled = 0
                skipped = 0
                for child in os.listdir(path):
                    cp = os.path.join(path, child)
                    if is_whitelisted(cp, wl):
                        skipped += 1
                        continue
                    res = safe_recycle(cp, reason="Windows Temp safe cleanup", write_memo=False)
                    if res.get("ok"):
                        recycled += 1
                    else:
                        skipped += 1
                actions.append({"id": "user_temp", "recycled": recycled, "skipped_locked": skipped})
            else:
                res = safe_recycle(path, reason=f"Clean {item['name']}", write_memo=False)
                actions.append({"id": cid, "path": path, "ok": res.get("ok", False)})

    return {
        "dry_run": False,
        "estimated_bytes": total_est,
        "estimated_str": format_size(total_est),
        "actions": actions,
    }


def clean_playwright(dry_run: bool = True) -> Dict[str, Any]:
    pw_dir = os.path.expandvars(r"%LOCALAPPDATA%\ms-playwright")
    if not os.path.isdir(pw_dir):
        return {"found": False, "candidates": [], "total_bytes": 0}

    groups: Dict[str, List[tuple[int, str, str]]] = {}
    for item in os.listdir(pw_dir):
        full_p = os.path.join(pw_dir, item)
        if not os.path.isdir(full_p):
            continue
        m = re.match(r"^(chromium|chromium_headless_shell|firefox|webkit)-(\d+)$", item, re.IGNORECASE)
        if m:
            groups.setdefault(m.group(1).lower(), []).append((int(m.group(2)), item, full_p))

    candidates: List[Dict[str, Any]] = []
    kept: List[str] = []
    for _, versions in groups.items():
        versions.sort(key=lambda x: x[0], reverse=True)
        kept.append(versions[0][1])
        for _, name, p in versions[1:]:
            sz = get_dir_size(p)
            candidates.append({"name": name, "path": p, "size_bytes": sz, "size_str": format_size(sz)})

    total_b = sum(c["size_bytes"] for c in candidates)
    if not dry_run and candidates:
        with DiskReconciliation("Playwright Old Browsers Cleanup", "C"):
            for c in candidates:
                c["result"] = safe_recycle(c["path"], reason=f"Outdated Playwright browser {c['name']}", write_memo=False)

    return {
        "found": True,
        "dry_run": dry_run,
        "kept": kept,
        "candidates": candidates,
        "total_bytes": total_b,
        "total_str": format_size(total_b),
    }


def clean_edge_versions(dry_run: bool = True) -> Dict[str, Any]:
    edge_core = r"C:\Program Files (x86)\Microsoft\EdgeCore"
    if not os.path.isdir(edge_core):
        return {"found": False, "candidates": [], "total_bytes": 0}

    versions: List[tuple[List[int], str, str]] = []
    for item in os.listdir(edge_core):
        p = os.path.join(edge_core, item)
        if os.path.isdir(p) and re.match(r"^\d+\.\d+\.\d+\.\d+$", item):
            versions.append(([int(x) for x in item.split(".")], item, p))

    if len(versions) <= 1:
        return {"found": True, "dry_run": dry_run, "kept": [v[1] for v in versions], "candidates": [], "total_bytes": 0}

    versions.sort(key=lambda x: x[0], reverse=True)
    kept = [versions[0][1]]
    candidates = []
    for _, name, p in versions[1:]:
        sz = get_dir_size(p)
        candidates.append({"name": name, "path": p, "size_bytes": sz, "size_str": format_size(sz)})

    total_b = sum(c["size_bytes"] for c in candidates)
    if not dry_run and candidates:
        for c in candidates:
            c["result"] = safe_recycle(c["path"], reason=f"Outdated EdgeCore version {c['name']}", write_memo=False)

    return {
        "found": True,
        "dry_run": dry_run,
        "kept": kept,
        "candidates": candidates,
        "total_bytes": total_b,
        "total_str": format_size(total_b),
    }


def clean_dism(reset_base: bool = True, force: bool = False, dry_run: bool = False) -> Dict[str, Any]:
    winsxs_bytes = get_dir_size(r"C:\Windows\WinSxS", max_depth=2) if os.path.exists(r"C:\Windows\WinSxS") else 0
    winsxs_gb = winsxs_bytes / (1024 ** 3)

    if dry_run:
        return {
            "dry_run": True,
            "winsxs_bytes": winsxs_bytes,
            "winsxs_str": format_size(winsxs_bytes),
            "recommended": winsxs_gb >= WINSXS_RECOMMEND_THRESHOLD_GB,
            "reset_base": reset_base,
        }

    if winsxs_gb < WINSXS_RECOMMEND_THRESHOLD_GB and not force:
        return {
            "ok": False,
            "skipped": True,
            "winsxs_str": format_size(winsxs_bytes),
            "reason": (
                f"WinSxS is {format_size(winsxs_bytes)} (< {WINSXS_RECOMMEND_THRESHOLD_GB:.0f} GB healthy baseline). "
                "Pass --force to run DISM anyway."
            ),
        }

    if not is_admin():
        return {"ok": False, "error": "Administrator privileges required for DISM component cleanup."}

    cmd = ["Dism.exe", "/Online", "/Cleanup-Image", "/StartComponentCleanup"]
    if reset_base:
        cmd.append("/ResetBase")

    lines: List[str] = []
    with DiskReconciliation("DISM WinSxS Component Cleanup", "C"):
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
        )
        assert proc.stdout is not None
        for line in proc.stdout:
            s = line.strip()
            if s:
                print(f"  [DISM] {s}")
                lines.append(s)
        proc.wait()
        rc = proc.returncode

    return {"ok": rc == 0, "returncode": rc, "output_tail": lines[-10:]}
