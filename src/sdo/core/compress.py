"""Windows CompactOS and folder-level NTFS transparent compression (inspired by CompactGUI)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, List, Set, Tuple

from .system import DiskReconciliation, format_size, get_dir_size, is_admin, run_cmd

# Formats that are already heavily compressed and gain negligible space from NTFS LZX
SKIP_COMPRESS_EXTS: Set[str] = {
    ".mp4", ".mkv", ".avi", ".mov", ".webm", ".mp3", ".flac", ".aac", ".ogg",
    ".jpg", ".jpeg", ".png", ".webp", ".gif", ".heic",
    ".zip", ".7z", ".rar", ".gz", ".xz", ".bz2", ".zst", ".whl", ".jar",
    ".pdf", ".docx", ".xlsx", ".pptx", ".iso",
}

VALID_ALGORITHMS = {"xpress4k", "xpress8k", "xpress16k", "lzx"}


def query_compactos() -> Tuple[bool, str]:
    out, err, code = run_cmd(["compact.exe", "/compactos:query"], timeout=15)
    combined = (out + "\n" + err).strip()
    lower = combined.lower()
    enabled = (
        "in the compact state" in lower
        or "处于压缩状态" in combined
        or "is compact" in lower
    )
    return enabled, combined or f"compact.exe exited with {code}"


def set_compactos(enable: bool) -> Dict[str, Any]:
    if not is_admin():
        return {"ok": False, "error": "Administrator privileges required to toggle CompactOS."}
    flag = "/compactos:always" if enable else "/compactos:never"
    with DiskReconciliation(f"CompactOS {'Enable' if enable else 'Disable'}", "C"):
        out, err, code = run_cmd(["compact.exe", flag], timeout=600)
    return {"ok": code == 0, "returncode": code, "output": out or err}


def analyze_folder_compressibility(folder: str | Path) -> Dict[str, Any]:
    """Estimate compressible vs already-compressed bytes inside a folder."""
    abs_dir = os.path.abspath(str(folder))
    if not os.path.isdir(abs_dir):
        return {"ok": False, "error": f"Directory not found: {abs_dir}"}

    compressible_bytes = 0
    skipped_bytes = 0
    compressible_files = 0
    skipped_files = 0

    for root, _, files in os.walk(abs_dir):
        for f in files:
            fp = os.path.join(root, f)
            try:
                sz = os.path.getsize(fp)
            except Exception:
                continue
            ext = os.path.splitext(f.lower())[1]
            if ext in SKIP_COMPRESS_EXTS:
                skipped_bytes += sz
                skipped_files += 1
            else:
                compressible_bytes += sz
                compressible_files += 1

    total = compressible_bytes + skipped_bytes
    return {
        "ok": True,
        "path": abs_dir,
        "total_bytes": total,
        "total_str": format_size(total),
        "compressible_bytes": compressible_bytes,
        "compressible_str": format_size(compressible_bytes),
        "compressible_files": compressible_files,
        "skipped_bytes": skipped_bytes,
        "skipped_str": format_size(skipped_bytes),
        "skipped_files": skipped_files,
        "worth_compressing": compressible_bytes > 50 * 1024 * 1024 and (compressible_bytes / max(total, 1)) >= 0.25,
    }


def compress_folder(
    folder: str | Path,
    algorithm: str = "lzx",
    execute: bool = False,
) -> Dict[str, Any]:
    """Apply Windows WOF transparent compression (LZX/XPRESS) to a directory."""
    algo = algorithm.lower()
    if algo not in VALID_ALGORITHMS:
        return {"ok": False, "error": f"Unsupported algorithm '{algorithm}'. Choose from {sorted(VALID_ALGORITHMS)}."}

    analysis = analyze_folder_compressibility(folder)
    if not analysis.get("ok"):
        return analysis

    if not execute:
        analysis["dry_run"] = True
        analysis["algorithm"] = algo
        return analysis

    abs_dir = analysis["path"]
    drive = os.path.splitdrive(abs_dir)[0].rstrip(":") or "C"
    with DiskReconciliation(f"NTFS Compress ({algo.upper()}): {os.path.basename(abs_dir)}", drive):
        out, err, code = run_cmd(
            ["compact.exe", "/c", f"/s:{abs_dir}", f"/exe:{algo}", "/i", "/q"],
            timeout=1800,
        )

    return {
        "ok": code == 0,
        "dry_run": False,
        "path": abs_dir,
        "algorithm": algo,
        "returncode": code,
        "summary": (out or err).splitlines()[-6:],
    }
