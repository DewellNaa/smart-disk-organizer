"""Deterministic forward-slash ZIP packaging for Smart Disk Organizer.

Usage:
    python tools/package.py <bundle_dir> <output_zip> [--turbo-engines DIR]

Writes SHA256SUMS.txt inside the bundle before zipping, then prints the
archive SHA-256 to stdout so callers can build an external manifest.
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("bundle")
    ap.add_argument("output")
    ap.add_argument("--turbo-engines", help="directory with czkawka_cli.exe to bundle")
    ap.add_argument("--tag", default="v2.3.1")
    args = ap.parse_args()

    bundle = Path(args.bundle).resolve()
    output = Path(args.output).resolve()
    if not bundle.is_dir():
        print(f"Bundle not found: {bundle}", file=sys.stderr)
        return 1

    # Never mutate the source bundle: stage into a temp copy so light and turbo
    # builds can be produced from the same directory in any order.
    staging_root = Path(tempfile.mkdtemp(prefix="sdo-package-"))
    staging = staging_root / "SmartDiskOrganizer"
    try:
        shutil.copytree(bundle, staging)
        bundle = staging

        # Optional Turbo mode: bundle MIT-licensed Czkawka CLI next to the app executable.
        # Everything's es.exe is NOT bundled (requires a running Everything desktop service).
        bundled_bins = ["SmartDiskOrganizer.exe"]
        if args.turbo_engines:
            src = Path(args.turbo_engines).resolve()
            candidate = src / "czkawka_cli.exe"
            if candidate.is_file():
                shutil.copy2(candidate, bundle / "czkawka_cli.exe")
                bundled_bins.append("czkawka_cli.exe")
                print(f"bundled czkawka_cli.exe ({candidate.stat().st_size:,} bytes)")
            else:
                print(f"engine not found, skipped: {candidate}", file=sys.stderr)

        exe = bundle / "SmartDiskOrganizer.exe"
        if not exe.is_file():
            print(f"EXE not found: {exe}", file=sys.stderr)
            return 1

        # A ZIP cannot contain its own hash, so the inner manifest lists the executables.
        hash_lines = [f"{sha256(bundle / name)}  {name}" for name in bundled_bins]
        manifest = bundle / "SHA256SUMS.txt"
        manifest.write_text(
            f"# Smart Disk Organizer {args.tag}\n"
            "# Verify the archive itself with the SHA256SUMS.txt published next to the ZIP.\n"
            + "\n".join(hash_lines)
            + "\n",
            encoding="utf-8",
        )

        output.parent.mkdir(parents=True, exist_ok=True)
        if output.exists():
            output.unlink()
        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            for path in sorted(bundle.rglob("*")):
                if path.is_file():
                    zf.write(path, path.relative_to(bundle).as_posix())

        print(f"archive: {output}")
        print(f"size: {output.stat().st_size:,} bytes")
        print(f"sha256: {sha256(output)}")
        return 0
    finally:
        shutil.rmtree(staging_root, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
