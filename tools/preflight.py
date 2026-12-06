"""Pre-release flight check for Smart Disk Organizer.

Runs four layers against an isolated sandbox:
  1. unit      - full pytest suite
  2. smoke     - every CLI subcommand with --json must exit 0 and emit valid JSON
  3. real      - organize -> junction -> rollback cycle on a fake drive
  4. artifact  - built ZIP contains docs and its checksums match the real bytes

Usage:
    uv run python tools/preflight.py
    uv run python tools/preflight.py --zip /path/to/SmartDiskOrganizer-v2.3.0-hardened-win64.zip
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import List, Tuple

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
sys.path.insert(0, str(SRC))


class Check:
    def __init__(self) -> None:
        self.rows: List[Tuple[str, str, str]] = []

    def add(self, layer: str, name: str, ok: bool, detail: str = "") -> None:
        self.rows.append((layer, name, "PASS" if ok else "FAIL", detail))

    def report(self) -> int:
        width = max(len(r[1]) for r in self.rows) + 2
        print(f"{'LAYER':<10}{'CHECK':<{width}}{'RESULT'}")
        print("-" * (10 + width + 8))
        for layer, name, result, detail in self.rows:
            print(f"{layer:<10}{name:<{width}}{result}{('  ' + detail) if detail else ''}")
        failed = [r for r in self.rows if r[2] == "FAIL"]
        print("-" * (10 + width + 8))
        print(f"TOTAL {len(self.rows)}  PASS {len(self.rows) - len(failed)}  FAIL {len(failed)}")
        return 1 if failed else 0


def run_pytest(check: Check) -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--strict-markers"],
        cwd=ROOT, capture_output=True, text=True,
    )
    tail = proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else proc.stderr[-200:]
    check.add("unit", "pytest -q --strict-markers", proc.returncode == 0, tail)


def cli(argv: List[str], env: dict) -> Tuple[int, str, str]:
    proc = subprocess.run(
        [sys.executable, "-m", "sdo", *argv],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=120,
    )
    return proc.returncode, proc.stdout, proc.stderr


def run_smoke(check: Check, sandbox: Path, env: dict) -> None:
    empty = sandbox / "empty"
    empty.mkdir(exist_ok=True)
    fake_file = sandbox / "sample.bin"
    fake_file.write_bytes(b"x" * 1024)

    cases = [
        ("engines", ["engines", "--json"]),
        ("diagnose", ["diagnose", "--json"]),
        ("diagnose --full", ["diagnose", "--full", "--json"]),
        ("clean dry-run", ["clean", "--json"]),
        ("clean --playwright --edge", ["clean", "--playwright", "--edge", "--json"]),
        ("clean-dism dry-run", ["clean-dism", "--dry-run", "--json"]),
        ("purge dry-run", ["purge", str(empty), "--json"]),
        ("analyze", ["analyze", str(empty), "--json"]),
        ("organize dry-run", ["organize", str(empty), "--json"]),
        ("whitelist list", ["whitelist", "list", "--json"]),
        ("history", ["history", "--json"]),
        ("compact-vhdx discover", ["compact-vhdx", "--json"]),
        ("radar sandbox", ["radar", "--drives", str(empty), "--min-size-mb", "0", "--json"]),
        ("installers sandbox", ["installers", str(empty), "--json"]),
        ("dedupe sandbox", ["dedupe", str(empty), "--min-size-mb", "0", "--json"]),
        ("recycle dry-run", ["recycle", str(fake_file), "--dry-run", "--json"]),
        ("treemap", ["treemap", str(empty), "--json"]),
        ("compress analyze", ["compress", str(empty), "--json"]),
        ("relocate scan", ["relocate", "--json"]),
    ]
    for name, argv in cases:
        try:
            rc, out, err = cli(argv, env)
            ok = rc == 0
            detail = ""
            if ok:
                try:
                    json.loads(out)
                except Exception as exc:
                    ok, detail = False, f"invalid JSON: {exc}"
            if not ok:
                detail = detail or (err.strip().splitlines() or [out.strip()[-120:]])[-1]
            check.add("smoke", name, ok, detail[:120])
        except subprocess.TimeoutExpired:
            check.add("smoke", name, False, "timeout 120s")


def run_real_cycle(check: Check, sandbox: Path, env: dict) -> None:
    drive = sandbox / "fake_drive"
    drive.mkdir(exist_ok=True)
    project = drive / "my_projects"
    project.mkdir(exist_ok=True)
    (project / "readme.txt").write_text("hello", encoding="utf-8")

    rc, out, _ = cli(["organize", str(drive), "--execute", "--json"], env)
    ok = rc == 0
    ledger = ""
    if ok:
        try:
            ledger = json.loads(out).get("ledger_path", "")
        except Exception:
            ok = False
    moved = (drive / "01_Workspaces" / "my_projects" / "readme.txt").exists()
    check.add("real", "organize --execute + Junction", ok and moved, ledger[-50:])

    from sdo.core.system import is_junction_or_reparse

    check.add("real", "original path is a Junction", is_junction_or_reparse(project))

    if ledger and Path(ledger).exists():
        rc, out, _ = cli(["rollback", ledger, "--json"], env)
        ok = rc == 0
        try:
            ok = ok and json.loads(out).get("ok") is True
        except Exception:
            ok = False
        restored = project.is_dir() and not (drive / "01_Workspaces" / "my_projects").exists()
        check.add("real", "rollback restores original", ok and restored)
    else:
        check.add("real", "rollback restores original", False, "no ledger produced")

    # Negative tests: guards must refuse dangerous targets.
    root = os.path.abspath(os.sep)
    rc, out, _ = cli(["recycle", root, "--dry-run", "--json"], env)
    refused = rc == 0 and "root" in out.lower()
    check.add("real", "guard refuses filesystem root", refused)

    keep = sandbox / "keep_me"
    keep.mkdir(exist_ok=True)
    cli(["whitelist", "add", str(keep), "--json"], env)
    rc, out, _ = cli(["recycle", str(keep), "--dry-run", "--json"], env)
    check.add("real", "guard refuses whitelisted path", rc == 0 and "whitelist" in out.lower())
    cli(["whitelist", "remove", str(keep), "--json"], env)


def run_artifact_check(check: Check, zip_path: Path) -> None:
    if not zip_path.exists():
        check.add("artifact", "ZIP exists", False, str(zip_path))
        return
    check.add("artifact", "ZIP exists", True, f"{zip_path.stat().st_size:,} bytes")
    with zipfile.ZipFile(zip_path) as zf:
        names = set(zf.namelist())
        required = {
            "SmartDiskOrganizer.exe", "README.md", "README_CN.md",
            "LICENSE", "PRIVACY.md", "SHA256SUMS.txt",
        }
        missing = required - names
        check.add("artifact", "docs + exe inside ZIP", not missing, ",".join(sorted(missing)))
        backslashes = [n for n in names if "\\" in n]
        check.add("artifact", "forward-slash entry names", not backslashes, f"{len(backslashes)} bad")

        manifest = zf.read("SHA256SUMS.txt").decode("utf-8", "replace")
        expected = ""
        for line in manifest.splitlines():
            if line and not line.startswith("#") and line.endswith("SmartDiskOrganizer.exe"):
                expected = line.split()[0].lower()
        import hashlib

        actual = hashlib.sha256(zf.read("SmartDiskOrganizer.exe")).hexdigest()
        check.add("artifact", "inner EXE checksum", expected == actual, actual[:16])


def check_turbo(check: Check, light_zip: Path) -> None:
    """Turbo build must bundle Czkawka (MIT) without es.exe; light build must bundle neither."""
    turbo = light_zip.with_name(light_zip.name.replace("-win64.zip", "-turbo-win64.zip"))
    if not turbo.exists():
        check.add("artifact", "Turbo ZIP exists", False, str(turbo))
        return
    check.add("artifact", "Turbo ZIP exists", True, f"{turbo.stat().st_size:,} bytes")
    with zipfile.ZipFile(turbo) as zf:
        names = set(zf.namelist())
        check.add("artifact", "Turbo bundles Czkawka", "czkawka_cli.exe" in names)
        check.add("artifact", "Turbo omits es.exe", "es.exe" not in names)
        if "czkawka_cli.exe" in names:
            cz = zf.read("czkawka_cli.exe")
            check.add("artifact", "Czkawka PE header", cz[:2] == b"MZ", f"{len(cz):,} bytes")
    with zipfile.ZipFile(light_zip) as zf:
        names = set(zf.namelist())
        leaked = {"czkawka_cli.exe", "es.exe"} & names
        check.add("artifact", "Light ZIP has no engines", not leaked, ",".join(sorted(leaked)))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--zip",
        default=str(Path("D:/WorkBuddy-Data/workspace/smart-disk-organizer/SmartDiskOrganizer-v2.3.2-win64.zip")),
    )
    args = ap.parse_args()

    check = Check()
    sandbox = Path(tempfile.mkdtemp(prefix="sdo-preflight-"))
    env = dict(os.environ)
    env["SDO_HOME"] = str(sandbox / "sdo_home")
    env["PYTHONPATH"] = str(SRC) + os.pathsep + env.get("PYTHONPATH", "")
    try:
        run_pytest(check)
        run_smoke(check, sandbox, env)
        run_real_cycle(check, sandbox, env)
        run_artifact_check(check, Path(args.zip))
        check_turbo(check, Path(args.zip))
    finally:
        shutil.rmtree(sandbox, ignore_errors=True)
    return check.report()


if __name__ == "__main__":
    raise SystemExit(main())
