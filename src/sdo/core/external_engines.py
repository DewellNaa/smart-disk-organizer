"""Discovery and adapters for best-in-class external scan engines.

Everything (voidtools) powers large-file radar; Czkawka powers exact dedupe.
Both are optional: sdo falls back to its own pure-Python scanners when the
external binary is absent. All spawning uses CREATE_NO_WINDOW so the GUI
never flashes a console.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..config import is_whitelisted, load_whitelist
from .system import SYSTEM_EXCLUDED_DIRS, format_size, run_cmd


def _bundled_search_dirs() -> List[Path]:
    """Return candidate directories where bundled binaries may live."""
    dirs: List[Path] = []
    if getattr(sys, "frozen", False):
        dirs.append(Path(sys.executable).resolve().parent)
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        mp = Path(meipass)
        dirs.append(mp)
        dirs.append(mp.parent)
    else:
        dirs.append(Path(__file__).resolve().parent)

    seen: set[Path] = set()
    unique: List[Path] = []
    for d in dirs:
        if d not in seen:
            seen.add(d)
            unique.append(d)
    return unique


def _find_cli(exe_name: str, which_names: tuple[str, ...], extra_paths: tuple[Path, ...]) -> Optional[str]:
    """Locate an external CLI binary, prioritizing bundled copy when frozen."""
    bundled: List[Path] = []
    for d in _bundled_search_dirs():
        bundled.append(d / exe_name)
        bundled.append(d / "_internal" / exe_name)

    if getattr(sys, "frozen", False):
        for c in bundled:
            if c.is_file():
                return str(c)
        for name in which_names:
            found = shutil.which(name)
            if found:
                return found
    else:
        for name in which_names:
            found = shutil.which(name)
            if found:
                return found
        for c in bundled:
            if c.is_file():
                return str(c)

    for c in extra_paths:
        if c.is_file():
            return str(c)
    return None


# --- Everything (es.exe) -------------------------------------------------

def find_everything_cli() -> Optional[str]:
    """Locate es.exe via bundled dir, PATH, or common install paths."""
    return _find_cli(
        "es.exe",
        ("es",),
        (
            Path(r"D:\everything\es.exe"),
            Path(r"C:\Program Files\Everything\es.exe"),
            Path(r"C:\Program Files (x86)\Everything\es.exe"),
        ),
    )


# --- Czkawka (czkawka_cli.exe) -------------------------------------------

def find_czkawka_cli() -> Optional[str]:
    """Locate czkawka_cli.exe via bundled dir, PATH, or common paths (incl. WinGet)."""
    extra: List[Path] = [
        Path(r"C:\Program Files\Czkawka\czkawka_cli.exe"),
        Path(os.path.expanduser(r"~\scoop\apps\czkawka\current\czkawka_cli.exe")),
    ]
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        wg_root = Path(local_app_data) / "Microsoft" / "WinGet" / "Packages"
        if wg_root.is_dir():
            extra.extend(sorted(wg_root.glob("qarmin.czkawka.cli_*/windows_czkawka_cli.exe")))
            extra.extend(sorted(wg_root.glob("qarmin.czkawka.cli_*/czkawka_cli.exe")))
    return _find_cli(
        "czkawka_cli.exe",
        ("czkawka_cli", "czkawka", "windows_czkawka_cli"),
        tuple(extra),
    )


def _no_window_kwargs() -> Dict[str, Any]:
    if sys.platform == "win32":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    return {}


def probe_everything_ipc(exe: Optional[str] = None, timeout: int = 3) -> bool:
    """Return True if es.exe can reach a running Everything IPC instance."""
    target = exe or find_everything_cli()
    if not target:
        return False
    try:
        _, _, rc = run_cmd([target, "-get-result-count"], timeout=timeout)
        return rc == 0
    except Exception:
        return False


def engines_status() -> Dict[str, Any]:
    """Report which external engines are available, for CLI and GUI display."""
    es = find_everything_cli()
    es_ipc = probe_everything_ipc(es) if es else False
    cz = find_czkawka_cli()
    if es and es_ipc:
        es_label = "Everything (es.exe)"
    elif es:
        es_label = "Everything (es.exe, IPC offline -> fallback scandir)"
    else:
        es_label = "built-in scandir"
    return {
        "everything": {
            "available": bool(es and es_ipc),
            "ipc_ok": es_ipc,
            "path": es,
            "engine": es_label,
        },
        "czkawka": {"available": bool(cz), "path": cz, "engine": "Czkawka (Rust)" if cz else "built-in Python"},
    }


def czkawka_duplicates(
    root_path: str | Path,
    min_size_bytes: int,
    max_groups: int = 50,
    threads: int = 0,
    timeout: int = 600,
    whitelist: Optional[List[str]] = None,
) -> Optional[Dict[str, Any]]:
    """Run Czkawka's Rust duplicate scanner. Returns None if unavailable/failed.

    The returned dict uses the same shape as sdo.core.dedupe.find_duplicates.
    Never deletes anything: -D NONE is always passed.
    """
    exe = find_czkawka_cli()
    if not exe:
        return None
    abs_root = os.path.abspath(str(root_path))
    if not os.path.isdir(abs_root):
        return None

    wl = load_whitelist() if whitelist is None else whitelist
    excluded_names = {x.lower() for x in SYSTEM_EXCLUDED_DIRS} | {".git"}

    def _is_excluded(file_path: str) -> bool:
        if is_whitelisted(file_path, wl):
            return True
        try:
            rel = os.path.relpath(os.path.abspath(file_path), abs_root)
        except ValueError:
            return False
        if rel == ".." or rel.startswith(".." + os.sep):
            return False
        return any(part.lower() in excluded_names for part in rel.split(os.sep) if part and part != ".")

    tmp = Path(tempfile.mkdtemp(prefix="sdo-czk-"))
    out = tmp / "dupes.json"
    cmd = [
        exe, "dup", "-d", abs_root,
        "-m", str(max(1, int(min_size_bytes))),
        "-C", str(out),
        "-N", "-M", "-D", "NONE", "-W", "-H",
        "-T", str(max(0, int(threads))),
    ]
    try:
        subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, **_no_window_kwargs())
        if not out.exists():
            return None
        raw = json.loads(out.read_text(encoding="utf-8", errors="replace"))
        if not isinstance(raw, dict):
            return None

        groups: List[Dict[str, Any]] = []
        for size_s, buckets in raw.items():
            try:
                size = int(size_s)
            except (TypeError, ValueError):
                continue
            if not isinstance(buckets, list) or not buckets:
                continue

            if any(isinstance(b, list) for b in buckets):
                bucket_list = [[x for x in b if isinstance(x, dict)] for b in buckets if isinstance(b, list)]
            else:
                bucket_list = [[x for x in buckets if isinstance(x, dict)]]

            for bucket in bucket_list:
                if len(bucket) < 2:
                    continue
                by_hash: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
                for item in bucket:
                    by_hash[str(item.get("hash") or "")].append(item)

                # If items carry distinct non-empty hashes, preserve each hash group separately.
                non_empty_hashes = {h for h in by_hash if h}
                subgroups = list(by_hash.values()) if len(non_empty_hashes) > 1 else [bucket]

                for sub in subgroups:
                    files = sorted({
                        str(x.get("path", ""))
                        for x in sub
                        if x.get("path") and not _is_excluded(str(x.get("path", "")))
                    })
                    if len(files) < 2:
                        continue
                    bucket_hash = next((str(x.get("hash", "")) for x in sub if x.get("hash")), "")
                    wasted = size * (len(files) - 1)
                    groups.append({
                        "engine": "czkawka",
                        "blake2b": bucket_hash[:16],
                        "file_size_bytes": size,
                        "file_size_str": format_size(size),
                        "wasted_bytes": wasted,
                        "wasted_str": format_size(wasted),
                        "copies": len(files),
                        "files": files,
                    })

        groups.sort(key=lambda g: g["wasted_bytes"], reverse=True)
        total_wasted = sum(g["wasted_bytes"] for g in groups)
        return {
            "ok": True,
            "root": abs_root,
            "engine": "czkawka",
            "engine_detail": "Czkawka 12.x (Rust, multi-threaded)",
            "min_size_mb": round(min_size_bytes / (1024 * 1024), 3),
            "scanned_files": None,
            "group_count": len(groups),
            "total_wasted_bytes": total_wasted,
            "total_wasted_str": format_size(total_wasted),
            "groups": groups[:max_groups],
        }
    except Exception:
        return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _normalize_radar_scope(raw: str) -> Optional[str]:
    """Normalize a drive letter or directory path for es.exe ``-path`` queries."""
    s = str(raw).strip()
    if not s:
        return None
    if re.fullmatch(r"[A-Za-z]:?[\\/]*", s):
        return f"{s[0].upper()}:\\"
    return os.path.abspath(s).rstrip("\\/")


def everything_large_files(
    paths: List[str],
    min_size_bytes: int,
    top_n: int = 30,
    timeout: int = 30,
) -> Optional[Dict[str, Any]]:
    """Query Everything's es.exe with -json for instant MFT-backed results."""
    exe = find_everything_cli()
    if not exe:
        return None
    started = time.perf_counter()
    # Multiple -path switches intersect in es.exe; query each scope separately.
    if paths:
        norm = [p for p in (_normalize_radar_scope(x) for x in paths) if p]
        if not norm:
            return {
                "ok": True,
                "engine": "everything",
                "engine_detail": "Everything MFT index (es.exe, JSON)",
                "elapsed_sec": 0.0,
                "scanned_files": 0,
                "count": 0,
                "total_bytes": 0,
                "total_str": format_size(0),
                "items": [],
            }
        scopes: List[Optional[str]] = norm
    else:
        scopes = [None]
    size_query = f"size:>{min_size_bytes}"
    items: List[Dict[str, Any]] = []
    succeeded_scopes = 0
    try:
        from .radar import categorize_file  # lazy: avoids import cycle
        for scope in scopes:
            cmd = [exe, "-json", "-size", "-sort", "size", "-n", str(max(1, int(top_n)))]
            if scope:
                cmd.extend(["-path", scope])
            cmd.append(size_query)
            out, err, code = run_cmd(cmd, timeout=timeout)
            if code != 0:
                return None
            succeeded_scopes += 1
            if not out.strip():
                continue
            data = json.loads(out)
            # es.exe emits a bare JSON array: [{"filename":..., "size":...}]
            if isinstance(data, list):
                results = data
            elif isinstance(data, dict):
                results = data.get("results") or data.get("Results") or []
            else:
                continue
            if not isinstance(results, list):
                continue
            for r in results:
                if not isinstance(r, dict):
                    continue
                path = str(r.get("filename") or r.get("full_path") or r.get("path") or r.get("name") or "")
                if not path:
                    continue
                size = int(r.get("size") or 0)
                items.append({
                    "path": path,
                    "size_bytes": size,
                    "size_str": format_size(size),
                    "category": categorize_file(os.path.basename(path)),
                })
        if succeeded_scopes == 0:
            return None
        # Merge, dedupe, keep the largest N across all scopes.
        unique: Dict[str, Dict[str, Any]] = {i["path"]: i for i in items}
        ranked = sorted(unique.values(), key=lambda x: x["size_bytes"], reverse=True)[: max(1, int(top_n))]
        total_bytes = sum(i["size_bytes"] for i in ranked)
        return {
            "ok": True,
            "engine": "everything",
            "engine_detail": "Everything MFT index (es.exe, JSON)",
            "elapsed_sec": round(time.perf_counter() - started, 3),
            "scanned_files": len(items),
            "count": len(ranked),
            "total_bytes": total_bytes,
            "total_str": format_size(total_bytes),
            "items": ranked,
        }
    except Exception:
        return None


def _extract_similar_groups(raw: Any) -> List[List[Dict[str, Any]]]:
    """Normalize Czkawka similar image/video JSON payloads to list-of-group-dicts."""
    groups: List[List[Dict[str, Any]]] = []
    if isinstance(raw, list):
        for entry in raw:
            if isinstance(entry, list):
                items = [x for x in entry if isinstance(x, dict)]
                if len(items) >= 2:
                    groups.append(items)
            elif isinstance(entry, dict):
                # Some Czkawka versions wrap entries under a list field
                for val in entry.values():
                    if isinstance(val, list):
                        items = [x for x in val if isinstance(x, dict)]
                        if len(items) >= 2:
                            groups.append(items)
    elif isinstance(raw, dict):
        for val in raw.values():
            if not isinstance(val, list):
                continue
            if any(isinstance(b, list) for b in val):
                for b in val:
                    if isinstance(b, list):
                        items = [x for x in b if isinstance(x, dict)]
                        if len(items) >= 2:
                            groups.append(items)
            else:
                items = [x for x in val if isinstance(x, dict)]
                if len(items) >= 2:
                    groups.append(items)
    return groups


def czkawka_similar_media(
    root_path: str | Path,
    kind: str = "image",
    min_size_bytes: int = 16384,
    max_difference: int = 5,
    tolerance: int = 10,
    max_groups: int = 50,
    threads: int = 0,
    timeout: int = 900,
    whitelist: Optional[List[str]] = None,
) -> Optional[Dict[str, Any]]:
    """Run Czkawka's perceptual similar image/video scanner (STRICTLY READ-ONLY).

    Always passes ``-D NONE`` so no files are ever modified or deleted.
    Returns ``None`` if Czkawka is unavailable or fails.
    """
    if kind not in ("image", "video"):
        raise ValueError(f"Unsupported similar media kind: {kind!r} (expected 'image' or 'video')")
    exe = find_czkawka_cli()
    if not exe:
        return None
    abs_root = os.path.abspath(str(root_path))
    if not os.path.isdir(abs_root):
        return None

    wl = load_whitelist() if whitelist is None else whitelist
    excluded_names = {x.lower() for x in SYSTEM_EXCLUDED_DIRS} | {".git"}

    def _is_excluded(file_path: str) -> bool:
        if is_whitelisted(file_path, wl):
            return True
        try:
            rel = os.path.relpath(os.path.abspath(file_path), abs_root)
        except ValueError:
            return False
        if rel == ".." or rel.startswith(".." + os.sep):
            return False
        return any(part.lower() in excluded_names for part in rel.split(os.sep) if part and part != ".")

    tmp = Path(tempfile.mkdtemp(prefix="sdo-czk-sim-"))
    out = tmp / f"similar_{kind}.json"
    cmd = [
        exe,
        kind,
        "-d", abs_root,
        "-m", str(max(1, int(min_size_bytes))),
        "-C", str(out),
        "-N", "-M", "-D", "NONE", "-W",
        "-T", str(max(0, int(threads))),
    ]
    if kind == "image":
        cmd.extend(["-s", str(max(0, min(40, int(max_difference))))])
    else:
        cmd.extend(["-t", str(max(0, min(20, int(tolerance))))])

    started = time.perf_counter()
    try:
        subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, **_no_window_kwargs())
        if not out.exists():
            return None
        raw = json.loads(out.read_text(encoding="utf-8", errors="replace"))
        raw_groups = _extract_similar_groups(raw)

        groups: List[Dict[str, Any]] = []
        for bucket in raw_groups:
            seen_paths: set[str] = set()
            entries: List[Dict[str, Any]] = []
            for item in bucket:
                fp = str(item.get("path") or "")
                if not fp or fp in seen_paths or _is_excluded(fp):
                    continue
                seen_paths.add(fp)
                size = int(item.get("size") or 0)
                if size == 0 and os.path.isfile(fp):
                    try:
                        size = os.path.getsize(fp)
                    except OSError:
                        size = 0
                w = int(item.get("width") or 0)
                h = int(item.get("height") or 0)
                resolution = f"{w}x{h}" if (w > 0 and h > 0) else ""
                ext = Path(fp).suffix.lstrip(".").upper() or "FILE"
                sim_val = item.get("similarity")
                if not sim_val and item.get("difference") is not None:
                    sim_val = f"diff:{item['difference']}"
                entries.append({
                    "path": fp,
                    "name": os.path.basename(fp),
                    "size_bytes": size,
                    "size_str": format_size(size),
                    "width": w,
                    "height": h,
                    "resolution": resolution,
                    "format": ext,
                    "similarity": str(sim_val or ""),
                    "duration": item.get("duration"),
                })
            if len(entries) < 2:
                continue
            entries.sort(key=lambda e: (e["width"] * e["height"], e["size_bytes"]), reverse=True)
            total_size = sum(e["size_bytes"] for e in entries)
            reclaimable = total_size - entries[0]["size_bytes"]
            groups.append({
                "count": len(entries),
                "total_bytes": total_size,
                "total_str": format_size(total_size),
                "reclaimable_bytes": reclaimable,
                "reclaimable_str": format_size(reclaimable),
                "files": entries,
            })

        groups.sort(key=lambda g: g["reclaimable_bytes"], reverse=True)
        total_reclaimable = sum(g["reclaimable_bytes"] for g in groups)
        return {
            "ok": True,
            "read_only": True,
            "root": abs_root,
            "kind": kind,
            "engine": "czkawka",
            "engine_detail": f"Czkawka (Rust, perceptual {kind})",
            "elapsed_sec": round(time.perf_counter() - started, 3),
            "group_count": len(groups),
            "total_reclaimable_bytes": total_reclaimable,
            "total_reclaimable_str": format_size(total_reclaimable),
            "groups": groups[:max_groups],
        }
    except Exception:
        return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
