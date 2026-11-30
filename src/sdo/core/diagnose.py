"""System storage topology, reserved files, CompactOS, and deep diagnostics."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, List

from .compress import query_compactos
from .system import (
    format_size,
    get_dir_size,
    get_drive_space,
    get_fixed_drives,
    render_bar,
    run_cmd,
)

WINSXS_RECOMMEND_THRESHOLD_GB = 12.0


def get_drive_summary() -> List[Dict[str, Any]]:
    summary: List[Dict[str, Any]] = []
    for d in get_fixed_drives():
        total, used, free = get_drive_space(d)
        if total <= 0:
            continue
        used_ratio = used / total
        summary.append(
            {
                "drive": f"{d}:",
                "total_bytes": total,
                "used_bytes": used,
                "free_bytes": free,
                "used_pct": round(used_ratio * 100, 1),
                "free_pct": round((free / total) * 100, 1),
            }
        )
    return summary


def get_reserved_files() -> List[Dict[str, Any]]:
    targets = [
        ("C:\\hiberfil.sys", "Hibernation image (cannot be moved off C:; shrink via `powercfg /h /type reduced` or disable via `powercfg -h off`)"),
        ("C:\\pagefile.sys", "Virtual memory paging file (can be relocated to secondary drive via SystemPropertiesAdvanced)"),
        ("C:\\swapfile.sys", "UWP app swap file"),
    ]
    rows: List[Dict[str, Any]] = []
    for path, note in targets:
        if os.path.exists(path):
            try:
                sz = os.path.getsize(path)
                rows.append({"path": path, "exists": True, "size_bytes": sz, "size_str": format_size(sz), "note": note})
            except Exception:
                rows.append({"path": path, "exists": True, "size_bytes": -1, "size_str": "Locked/Admin", "note": note})
        else:
            rows.append({"path": path, "exists": False, "size_bytes": 0, "size_str": "0 B", "note": note})
    return rows


def check_chrome_ondevice_ai_model() -> Dict[str, Any]:
    """Detect Chrome's ~4GB local OptGuideOnDeviceModel weights and report policy advice."""
    model_dir = Path(os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\User Data\OptGuideOnDeviceModel"))
    if not model_dir.exists():
        return {"found": False, "path": str(model_dir), "size_bytes": 0}
    sz = get_dir_size(model_dir)
    return {
        "found": sz > 100 * 1024 * 1024,
        "path": str(model_dir),
        "size_bytes": sz,
        "size_str": format_size(sz),
        "policy_hint": (
            'reg add "HKLM\\SOFTWARE\\Policies\\Google\\Chrome" '
            "/v GenAILocalFoundationalModelSettings /t REG_DWORD /d 1 /f"
        ),
    }


def scan_system_deep() -> Dict[str, Any]:
    """Inspect WinSxS, DriverStore, SoftwareDistribution, WSL2/Docker VHDX, and Chrome AI model."""
    winsxs_path = r"C:\Windows\WinSxS"
    winsxs_bytes = get_dir_size(winsxs_path, max_depth=2) if os.path.exists(winsxs_path) else 0
    winsxs_gb = winsxs_bytes / (1024 ** 3)

    soft_dist = r"C:\Windows\SoftwareDistribution\Download"
    soft_dist_bytes = get_dir_size(soft_dist) if os.path.exists(soft_dist) else 0

    driver_store = r"C:\Windows\System32\DriverStore\FileRepository"
    driver_bytes = get_dir_size(driver_store, max_depth=2) if os.path.exists(driver_store) else 0

    vhdx_hits: List[Dict[str, Any]] = []
    search_roots = [
        os.path.expandvars(r"%LOCALAPPDATA%\Packages"),
        os.path.expandvars(r"%LOCALAPPDATA%\Docker"),
    ]
    for root_dir in search_roots:
        if not os.path.exists(root_dir):
            continue
        for r, _, files in os.walk(root_dir):
            for f in files:
                if f.lower().endswith(".vhdx"):
                    fp = os.path.join(r, f)
                    try:
                        sz = os.path.getsize(fp)
                        vhdx_hits.append({"path": fp, "size_bytes": sz, "size_str": format_size(sz)})
                    except Exception:
                        pass

    chrome_ai = check_chrome_ondevice_ai_model()

    return {
        "winsxs": {
            "path": winsxs_path,
            "size_bytes": winsxs_bytes,
            "size_str": format_size(winsxs_bytes),
            "recommend_dism": winsxs_gb >= WINSXS_RECOMMEND_THRESHOLD_GB,
            "note": (
                "Above 12 GB threshold; `sdo clean-dism` is worthwhile."
                if winsxs_gb >= WINSXS_RECOMMEND_THRESHOLD_GB
                else "Below 12 GB healthy baseline (5.5~7 GB normal with hardlinks); DISM ResetBase not urgent."
            ),
        },
        "windows_update_download": {
            "path": soft_dist,
            "size_bytes": soft_dist_bytes,
            "size_str": format_size(soft_dist_bytes),
        },
        "driver_store": {
            "path": driver_store,
            "size_bytes": driver_bytes,
            "size_str": format_size(driver_bytes),
        },
        "vhdx_images": vhdx_hits,
        "chrome_ondevice_ai": chrome_ai,
    }


def diagnose(full: bool = False) -> Dict[str, Any]:
    drives = get_drive_summary()
    reserved = get_reserved_files()
    compact_enabled, compact_msg = query_compactos()
    report: Dict[str, Any] = {
        "drives": drives,
        "reserved_files": reserved,
        "compact_os": {"enabled": compact_enabled, "message": compact_msg},
    }
    if full:
        report["system_deep"] = scan_system_deep()
        ps_cmd = (
            "Get-Partition | Select-Object DiskNumber, PartitionNumber, DriveLetter, "
            "@{N='SizeGB';E={[math]::Round($_.Size/1GB,2)}}, Type | Format-Table -AutoSize | Out-String"
        )
        out, _, _ = run_cmd(["powershell", "-NoProfile", "-Command", ps_cmd], timeout=10)
        report["partition_topology"] = out
    return report


def print_diagnose_report(report: Dict[str, Any]) -> None:
    print("=" * 72)
    print("Smart Disk Organizer v2.0 — System Storage & Architecture Diagnosis")
    print("=" * 72)
    print("\n[1. Logical Drives]")
    for d in report["drives"]:
        bar = render_bar(d["used_pct"] / 100.0, width=20)
        print(
            f"  {d['drive']}  [{bar}] {d['used_pct']:5.1f}% used | "
            f"Free: {format_size(d['free_bytes'])} / Total: {format_size(d['total_bytes'])}"
        )

    print("\n[2. OS Reserved Files (C:\\)]")
    for rf in report["reserved_files"]:
        tag = "ACTIVE" if rf["exists"] else "OFF   "
        print(f"  [{tag}] {rf['path']:<18} {rf['size_str']}")

    print("\n[3. Windows CompactOS Transparent Compression]")
    co = report["compact_os"]
    state = "ENABLED (saving ~3-5 GB on OS binaries)" if co["enabled"] else "DISABLED (enable with `sdo compress --compactos on`)"
    print(f"  Status: {state}")

    if "system_deep" in report:
        sd = report["system_deep"]
        print("\n[4. Deep System & AI Storage Diagnostics]")
        ws = sd["winsxs"]
        print(f"  WinSxS               : {ws['size_str']} — {ws['note']}")
        print(f"  Update Download Cache: {sd['windows_update_download']['size_str']}")
        print(f"  DriverStore Repo     : {sd['driver_store']['size_str']}")
        if sd["vhdx_images"]:
            print("  WSL2/Docker VHDX     :")
            for v in sd["vhdx_images"]:
                print(f"    - {v['size_str']}  {v['path']}")
        cai = sd["chrome_ondevice_ai"]
        if cai.get("found"):
            print(f"  [!] Chrome On-Device AI Model detected: {cai['size_str']}")
            print(f"      Disable permanently (Admin): {cai['policy_hint']}")

    if report.get("partition_topology"):
        print("\n[5. Physical Partition Topology]")
        print(report["partition_topology"])
