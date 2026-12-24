"""Unified CLI entrypoint for Smart Disk Organizer (sdo) v2.0."""

from __future__ import annotations

import argparse
import json
import re
import sys
from typing import Any, List, Optional

from . import __version__
from .config import add_to_whitelist, load_whitelist, remove_from_whitelist
from .core.cleaner import (
    clean_dev_caches,
    clean_dism,
    clean_edge_versions,
    clean_playwright,
    scan_dev_caches,
)
from .core.compress import compress_folder, query_compactos, set_compactos
from .core.dedupe import find_duplicates
from .core.diagnose import diagnose, print_diagnose_report
from .core.external_engines import engines_status
from .core.organizer import analyze_drive, organize_drive, rollback_ledger
from .core.purge import purge_artifacts
from .core.radar import scan_installers, scan_radar
from .core.recycler import safe_recycle
from .core.relocate import relocate_directory, scan_appdata
from .core.similar import find_similar_media
from .core.system import configure_utf8_io, format_size, read_history, render_bar
from .core.treemap import generate_treemap_html
from .core.vhdx import compact_vhdx


def _emit_json(data: Any) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False))


def _print_banner() -> None:
    print(f"Smart Disk Organizer (sdo) v{__version__} — Developer-First Windows Disk Optimizer")


def _interactive_menu() -> int:
    _print_banner()
    print("-" * 72)
    print("  1. Diagnose system drives & reserved files (`sdo diagnose --full`)")
    print("  2. Scan developer & AI caches (`sdo clean --dry-run`)")
    print("  3. Scan dormant project build artifacts (`sdo purge <dir>`)")
    print("  4. Preview PARA drive organization (`sdo analyze D:`)")
    print("  5. Scan leftover installers (`sdo installers`)")
    print("  6. View recent audit history (`sdo history`)")
    print("  0. Exit")
    print("-" * 72)
    try:
        choice = input("Select an action [0-6]: ").strip()
    except (EOFError, KeyboardInterrupt):
        return 0

    if choice == "1":
        print_diagnose_report(diagnose(full=True))
    elif choice == "2":
        res = clean_dev_caches(dry_run=True)
        print(f"Estimated reclaimable dev/temp cache: {res['estimated_str']}")
        for t in res["targets"]:
            print(f"  - [{t['ecosystem']:<7}] {t['size_str']}  {t['name']} ({t['path']})")
    elif choice == "3":
        target = input("Workspace directory to scan: ").strip()
        if target:
            res = purge_artifacts(target, execute=False)
            print(f"Found {res['count']} dormant artifacts ({res['total_str']}):")
            for h in res["hits"][:20]:
                print(f"  - {h['size_str']}  ({h['dormant_days']}d)  {h['path']}")
    elif choice == "4":
        drv = input("Drive to analyze [D:]: ").strip() or "D:"
        res = analyze_drive(drv)
        if res.get("ok"):
            print(f"Config: {res['config_source']} | Planned moves: {res['planned_count']}")
            for cat, items in res["plan"].items():
                if items:
                    print(f"  [{cat}] ({len(items)} items)")
                    for it in items:
                        j = " +Junction" if it["junction_required"] else ""
                        print(f"    - {it['name']}{j}")
    elif choice == "5":
        res = scan_installers(execute=False)
        print(f"Found {res['count']} leftover installers ({res['total_str']}):")
        for h in res["hits"][:20]:
            print(f"  - {h['size_str']}  ({h['age_days']}d)  {h['path']}")
    elif choice == "6":
        for rec in read_history(limit=20):
            print(f"  [{rec['timestamp']}] {rec['event']:<14} {rec['summary']}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sdo",
        description=f"Smart Disk Organizer (sdo) v{__version__} — All-in-one Windows Disk Optimizer & PARA Organizer",
    )
    parser.add_argument("--version", action="version", version=f"sdo {__version__}")
    sub = parser.add_subparsers(dest="command")

    # diagnose
    p_eng = sub.add_parser("engines", help="Show which external scan engines are detected (Everything / Czkawka)")
    p_eng.add_argument("--json", action="store_true", help="Output structured JSON")

    p_diag = sub.add_parser("diagnose", help="Diagnose drives, reserved files, CompactOS, WinSxS, and AI caches")
    p_diag.add_argument("--full", action="store_true", help="Include deep WinSxS/VHDX/Chrome AI/partition topology")
    p_diag.add_argument("--json", action="store_true", help="Output structured JSON")

    # clean
    p_clean = sub.add_parser("clean", help="Safely clean dev/AI caches, Temp, and Electron updaters (dry-run by default)")
    p_clean.add_argument("--execute", action="store_true", help="Actually perform cleanup (default is dry-run preview)")
    p_clean.add_argument("--include-ai-models", action="store_true", help="Also include HuggingFace/PyTorch caches")
    p_clean.add_argument("--playwright", action="store_true", help="Also clean outdated Playwright browser revisions")
    p_clean.add_argument("--edge", action="store_true", help="Also clean outdated EdgeCore browser revisions")
    p_clean.add_argument("--json", action="store_true", help="Output structured JSON")

    # clean-dism
    p_dism = sub.add_parser("clean-dism", help="Run official DISM WinSxS component cleanup (with 12GB heuristic guard)")
    p_dism.add_argument("--no-resetbase", action="store_true", help="Keep ability to uninstall recent Windows updates")
    p_dism.add_argument("--force", action="store_true", help="Run even if WinSxS is below 12GB baseline")
    p_dism.add_argument("--dry-run", action="store_true", help="Inspect WinSxS size without running DISM")
    p_dism.add_argument("--json", action="store_true", help="Output structured JSON")

    # purge
    p_purge = sub.add_parser("purge", help="Sweep dormant project artifacts (node_modules, .venv, target, .next, dist)")
    p_purge.add_argument("path", help="Root workspace directory to scan")
    p_purge.add_argument("--days", type=int, default=30, help="Minimum project dormancy in days (default: 30)")
    p_purge.add_argument("--min-size-mb", type=float, default=10.0, help="Minimum artifact size in MB (default: 10)")
    p_purge.add_argument("--max-depth", type=int, default=5, help="Maximum directory recursion depth (default: 5)")
    p_purge.add_argument("--execute", action="store_true", help="Send matched artifacts to Recycle Bin")
    p_purge.add_argument("--json", action="store_true", help="Output structured JSON")

    # analyze (v1 compatible)
    p_ana = sub.add_parser("analyze", help="Analyze drive root for PARA + Johnny.Decimal classification")
    p_ana.add_argument("drive", nargs="?", default="D:", help="Target drive or directory (default: D:)")
    p_ana.add_argument("--drive", dest="drive_opt", help="Alias for drive (v1 compatibility)")
    p_ana.add_argument("--config", help="Path to custom taxonomy.json / taxonomy.yaml")
    p_ana.add_argument("--ai", action="store_true", help="Use local Ollama / OpenAI-compatible LLM for unclassified items")
    p_ana.add_argument("--ai-base-url", default="http://127.0.0.1:11434/v1", help="OpenAI-compatible base URL (default: Ollama)")
    p_ana.add_argument("--ai-model", default="gemma3:4b", help="Model name for AI fallback classification")
    p_ana.add_argument("--json", action="store_true", help="Output structured JSON")

    # organize
    p_org = sub.add_parser("organize", help="Organize drive root into PARA buckets with NTFS Junction preservation")
    p_org.add_argument("drive", nargs="?", default="D:", help="Target drive or directory (default: D:)")
    p_org.add_argument("--drive", dest="drive_opt", help="Alias for drive (v1 compatibility)")
    p_org.add_argument("--category", help="Only organize a specific category bucket")
    p_org.add_argument("--config", help="Path to custom taxonomy.json / taxonomy.yaml")
    p_org.add_argument("--ai", action="store_true", help="Use local Ollama / OpenAI-compatible LLM for unclassified items")
    p_org.add_argument("--ai-base-url", default="http://127.0.0.1:11434/v1", help="OpenAI-compatible base URL (default: Ollama)")
    p_org.add_argument("--ai-model", default="gemma3:4b", help="Model name for AI fallback classification")
    p_org.add_argument("--execute", action="store_true", help="Actually move files and create Junctions")
    p_org.add_argument("--json", action="store_true", help="Output structured JSON")

    # rollback
    p_rb = sub.add_parser("rollback", help="Atomically roll back an organize/relocate session from its JSON ledger")
    p_rb.add_argument("ledger", nargs="?", help="Path to JSON ledger file")
    p_rb.add_argument("--ledger", dest="ledger_opt", help="Alias for ledger path (v1 compatibility)")
    p_rb.add_argument("--json", action="store_true", help="Output structured JSON")

    # relocate
    p_rel = sub.add_parser("relocate", help="Scan AppData or relocate a large folder across drives with NTFS Junction")
    p_rel.add_argument("path", nargs="?", help="Directory to relocate (omit to scan bloated AppData folders)")
    p_rel.add_argument("--dst-root", help="Destination root folder on secondary drive")
    p_rel.add_argument("--min-size-mb", type=float, default=300.0, help="Minimum size when scanning AppData (default: 300)")
    p_rel.add_argument("--allow-pnpm", action="store_true", help="Override nested .pnpm safety guard")
    p_rel.add_argument("--execute", action="store_true", help="Actually relocate and create Junction")
    p_rel.add_argument("--json", action="store_true", help="Output structured JSON")

    # compress
    p_comp = sub.add_parser("compress", help="Manage CompactOS or NTFS transparent folder compression (LZX/XPRESS)")
    p_comp.add_argument("path", nargs="?", help="Directory to analyze or compress")
    p_comp.add_argument("--algo", default="lzx", choices=["xpress4k", "xpress8k", "xpress16k", "lzx"], help="Compression algorithm")
    p_comp.add_argument("--compactos", choices=["query", "on", "off"], help="Query or toggle Windows CompactOS")
    p_comp.add_argument("--execute", action="store_true", help="Actually run NTFS folder compression")
    p_comp.add_argument("--json", action="store_true", help="Output structured JSON")

    # radar
    p_rad = sub.add_parser("radar", help="Scan fixed drives for largest files")
    p_rad.add_argument("--drives", help="Comma-separated drives or paths (default: all fixed drives)")
    p_rad.add_argument("--min-size-mb", type=float, default=500.0, help="Minimum file size in MB (default: 500)")
    p_rad.add_argument("--top", type=int, default=30, help="Number of largest files to return (default: 30)")
    p_rad.add_argument("--json", action="store_true", help="Output structured JSON")

    # installers
    p_inst = sub.add_parser("installers", help="Hunt leftover installer binaries (.exe/.msi/.iso) in Downloads/Desktop")
    p_inst.add_argument("paths", nargs="*", help="Custom directories to scan (default: Downloads & Desktop)")
    p_inst.add_argument("--min-size-mb", type=float, default=5.0, help="Minimum installer size in MB (default: 5)")
    p_inst.add_argument("--days", type=int, default=0, help="Minimum age in days (default: 0)")
    p_inst.add_argument("--execute", action="store_true", help="Send found installers to Recycle Bin")
    p_inst.add_argument("--json", action="store_true", help="Output structured JSON")

    # dedupe
    p_ded = sub.add_parser("dedupe", help="3-stage fast duplicate file finder (size -> 4KB head/tail -> full BLAKE2b)")
    p_ded.add_argument("path", help="Directory to scan for exact duplicates")
    p_ded.add_argument("--min-size-mb", type=float, default=10.0, help="Minimum file size in MB (default: 10)")
    p_ded.add_argument("--max-groups", type=int, default=50, help="Maximum duplicate groups to display (default: 50)")
    p_ded.add_argument("--json", action="store_true", help="Output structured JSON")

    # similar (strictly read-only, never deletes)
    p_sim = sub.add_parser("similar", help="Read-only perceptual similar image/video finder (Czkawka, side-by-side HTML report)")
    p_sim.add_argument("path", help="Directory to scan for visually similar media")
    p_sim.add_argument("--kind", choices=["image", "video"], default="image", help="Media type to scan (default: image)")
    p_sim.add_argument("--min-size-kb", type=float, default=16.0, help="Minimum file size in KB (default: 16)")
    p_sim.add_argument("--max-diff", type=int, default=5, help="Max perceptual diff for images, 0-40 (default: 5)")
    p_sim.add_argument("--tolerance", type=int, default=10, help="Max frame diff tolerance for videos, 0-20 (default: 10)")
    p_sim.add_argument("--max-groups", type=int, default=50, help="Maximum similar groups to return (default: 50)")
    p_sim.add_argument("--html", action="store_true", help="Generate offline side-by-side HTML preview report")
    p_sim.add_argument("--out", help="Output HTML report path (implies --html)")
    p_sim.add_argument("--open", action="store_true", dest="open_browser", help="Open generated HTML report in browser (implies --html)")
    p_sim.add_argument("--json", action="store_true", help="Output structured JSON")

    # recycle
    p_rec = sub.add_parser("recycle", help="Safely send a file/folder to Windows Recycle Bin with recovery memo")
    p_rec.add_argument("path", help="File or directory to recycle")
    p_rec.add_argument("--reason", default="User requested cleanup", help="Audit reason")
    p_rec.add_argument("--no-memo", action="store_true", help="Do not write a recovery memo text file")
    p_rec.add_argument("--dry-run", action="store_true", help="Preview without recycling")
    p_rec.add_argument("--json", action="store_true", help="Output structured JSON")

    # whitelist
    p_wl = sub.add_parser("whitelist", help="Manage protected paths that SDO will never touch")
    p_wl.add_argument("action", choices=["list", "add", "remove"], default="list", nargs="?")
    p_wl.add_argument("path", nargs="?", help="Path to add or remove")
    p_wl.add_argument("--json", action="store_true", help="Output structured JSON")

    # history
    p_hist = sub.add_parser("history", help="Show structured audit history of cleanups, moves, and rollbacks")
    p_hist.add_argument("--limit", type=int, default=30, help="Number of recent records (default: 30)")
    p_hist.add_argument("--json", action="store_true", help="Output structured JSON")

    # compact-vhdx
    p_vhdx = sub.add_parser("compact-vhdx", help="Discover or compact WSL2/Docker .vhdx virtual disks (Optimize-VHD / diskpart)")
    p_vhdx.add_argument("path", nargs="?", help="Path to .vhdx file (omit to discover WSL2/Docker VHDX files)")
    p_vhdx.add_argument("--no-shutdown", action="store_true", help="Do not run `wsl --shutdown` before compacting")
    p_vhdx.add_argument("--execute", action="store_true", help="Actually compact the VHDX file (requires Administrator)")
    p_vhdx.add_argument("--json", action="store_true", help="Output structured JSON")

    # treemap
    p_tm = sub.add_parser("treemap", help="Multi-threaded scan + offline interactive HTML5 Treemap report (WizTree-style)")
    p_tm.add_argument("path", help="Directory or drive root to visualize")
    p_tm.add_argument("--out", help="Output HTML file path (default: ~/.smart-disk-organizer/reports/)")
    p_tm.add_argument("--max-depth", type=int, default=4, help="Maximum interactive drill-down depth (default: 4)")
    p_tm.add_argument("--workers", type=int, default=None, help="Concurrent scan worker threads (default: auto)")
    p_tm.add_argument("--open", action="store_true", dest="open_browser", help="Open generated HTML treemap in default browser")
    p_tm.add_argument("--json", action="store_true", help="Output structured JSON metadata")

    # gui
    p_gui = sub.add_parser("gui", help="Launch the standalone visual desktop GUI (zero external dependencies)")
    p_gui.add_argument("--port", type=int, default=0, help="Localhost port (default: auto free port)")
    p_gui.add_argument("--no-browser", action="store_true", help="Start local API server without opening window")

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    configure_utf8_io()
    parser = build_parser()
    args = parser.parse_args(argv)

    if not args.command:
        return _interactive_menu()

    if args.command == "engines":
        rep = engines_status()
        if args.json:
            _emit_json(rep)
        else:
            print("Scan engines:")
            for key, info in rep.items():
                mark = "OK" if info["available"] else "fallback"
                print(f"  [{mark:8}] {key:10} -> {info['engine']}")
                if info["path"]:
                    print(f"             {info['path']}")
        return 0

    if args.command == "diagnose":
        rep = diagnose(full=args.full)
        if args.json:
            _emit_json(rep)
        else:
            print_diagnose_report(rep)
        return 0

    if args.command == "clean":
        res: dict[str, Any] = {"dev_caches": clean_dev_caches(dry_run=not args.execute, include_ai_models=args.include_ai_models)}
        if args.playwright:
            res["playwright"] = clean_playwright(dry_run=not args.execute)
        if args.edge:
            res["edge"] = clean_edge_versions(dry_run=not args.execute)
        if args.json:
            _emit_json(res)
        else:
            dc = res["dev_caches"]
            mode = "DRY-RUN PREVIEW" if dc["dry_run"] else "EXECUTED"
            print(f"[{mode}] Developer & Temp Caches — Estimated: {dc['estimated_str']}")
            if dc["dry_run"]:
                for t in dc["targets"]:
                    print(f"  - [{t['ecosystem']:<7}] {t['size_str']}  {t['name']} ({t['path']})")
                print("\nRun with `--execute` to reclaim space safely.")
            else:
                for a in dc["actions"]:
                    print(f"  - {a}")
            if "playwright" in res:
                pw = res["playwright"]
                print(f"\n[Playwright] Kept: {pw.get('kept', [])} | Outdated: {len(pw.get('candidates', []))} ({pw.get('total_str', '0 B')})")
            if "edge" in res:
                ed = res["edge"]
                print(f"\n[EdgeCore] Kept: {ed.get('kept', [])} | Outdated: {len(ed.get('candidates', []))} ({ed.get('total_str', '0 B')})")
        return 0

    if args.command == "clean-dism":
        res = clean_dism(reset_base=not args.no_resetbase, force=args.force, dry_run=args.dry_run)
        if args.json:
            _emit_json(res)
        else:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0 if res.get("ok", True) else 1

    if args.command == "purge":
        res = purge_artifacts(
            args.path,
            min_days=args.days,
            min_size_mb=args.min_size_mb,
            max_depth=args.max_depth,
            execute=args.execute,
        )
        if args.json:
            _emit_json(res)
        else:
            mode = "DRY-RUN" if res["dry_run"] else "EXECUTED"
            print(f"[{mode}] Dormant Artifacts in {res['root']} (>= {args.days}d, >= {args.min_size_mb}MB)")
            print(f"Matched: {res['count']} directories | Total: {res['total_str']}")
            max_sz = max((h["size_bytes"] for h in res["hits"]), default=1)
            for h in res["hits"]:
                bar = render_bar(h["size_bytes"] / max(max_sz, 1), width=12)
                print(f"  [{bar}] {h['size_str']}  ({h['dormant_days']:5.1f}d)  {h['path']}")
            if res["dry_run"] and res["count"] > 0:
                print("\nPass `--execute` to send these dormant artifacts to Recycle Bin.")
        return 0

    if args.command == "analyze":
        drv = args.drive_opt or args.drive
        res = analyze_drive(
            drv,
            config_path=args.config,
            use_ai=args.ai,
            ai_base_url=args.ai_base_url,
            ai_model=args.ai_model,
        )
        if args.json:
            _emit_json(res)
        else:
            if not res.get("ok"):
                print(f"Error: {res.get('error')}")
                return 1
            print(f"Drive: {res['drive']} | Rules: {res['config_source']} | Planned: {res['planned_count']}")
            if res.get("ai_classified_count"):
                print(f"AI Fallback Classified: {res['ai_classified_count']} items")
            if res.get("ai_warning"):
                print(f"[AI Warning] {res['ai_warning']}")
            for cat, items in res["plan"].items():
                if not items:
                    continue
                print(f"\n[{cat}] ({len(items)} items)")
                for it in items:
                    tag = " [Junction]" if it["junction_required"] else ""
                    ai_tag = " [AI]" if it.get("classified_by") == "ai" else ""
                    print(f"  - {it['name']}{tag}{ai_tag}")
            if res["unclassified"]:
                print(f"\n[Unclassified] ({len(res['unclassified'])} items — untouched)")
                for u in res["unclassified"][:20]:
                    print(f"  - {u['name']}")
        return 0

    if args.command == "organize":
        drv = args.drive_opt or args.drive
        res = organize_drive(
            drv,
            category_filter=args.category,
            config_path=args.config,
            execute=args.execute,
            use_ai=args.ai,
            ai_base_url=args.ai_base_url,
            ai_model=args.ai_model,
        )
        if args.json:
            _emit_json(res)
        else:
            if not res.get("ok") and res.get("error"):
                print(f"Error: {res['error']}")
                return 1
            if res.get("dry_run"):
                print(f"[DRY-RUN] {res['count']} planned operations on {res['drive']} (rules: {res['config_source']})")
                for op in res["operations"]:
                    tag = " +Junction" if op["junction_required"] else ""
                    print(f"  {op['src']}  ->  {op['dst']}{tag}")
                if res["count"] > 0:
                    print("\nPass `--execute` to apply changes with atomic rollback ledger.")
            else:
                print(f"[EXECUTED] Succeeded: {res['succeeded']} | Failed: {res['failed']}")
                print(f"Rollback ledger saved: {res['ledger_path']}")
        return 0

    if args.command == "rollback":
        lp = args.ledger_opt or args.ledger
        if not lp:
            print("Error: please specify a ledger JSON file path.")
            return 1
        res = rollback_ledger(lp)
        if args.json:
            _emit_json(res)
        else:
            if not res.get("ok") and res.get("error"):
                print(f"Error: {res['error']}")
                return 1
            print(f"Rollback complete: reverted {res['reverted']} items ({len(res['errors'])} errors).")
        return 0 if res.get("ok") else 1

    if args.command == "relocate":
        if not args.path:
            rows = scan_appdata(min_size_mb=args.min_size_mb)
            if args.json:
                _emit_json(rows)
            else:
                print(f"AppData Directories >= {args.min_size_mb:.0f} MB (and existing Junctions):")
                for r in rows:
                    print(f"  [{r['scope']:<7}] {r['size_str']:>10}  {r['path']}")
            return 0
        res = relocate_directory(
            args.path,
            dst_root=args.dst_root,
            dry_run=not args.execute,
            allow_pnpm=args.allow_pnpm,
        )
        if args.json:
            _emit_json(res)
        else:
            if not res.get("ok"):
                print(f"Blocked/Error: {res.get('error')}")
                return 1
            mode = "DRY-RUN" if res["dry_run"] else "EXECUTED"
            print(f"[{mode}] {res['src']} -> {res['dst']} ({res['size_str']})")
            if res.get("ledger_path"):
                print(f"Rollback ledger: {res['ledger_path']}")
        return 0

    if args.command == "compress":
        if args.compactos:
            if args.compactos == "query":
                enabled, msg = query_compactos()
                res = {"enabled": enabled, "message": msg}
            else:
                res = set_compactos(args.compactos == "on")
            if args.json:
                _emit_json(res)
            else:
                print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0
        if not args.path:
            enabled, msg = query_compactos()
            print(f"CompactOS: {'ENABLED' if enabled else 'DISABLED'} — {msg}")
            return 0
        res = compress_folder(args.path, algorithm=args.algo, execute=args.execute)
        if args.json:
            _emit_json(res)
        else:
            if not res.get("ok"):
                print(f"Error: {res.get('error')}")
                return 1
            if res.get("dry_run"):
                print(f"[DRY-RUN] Compressibility analysis for {res['path']} (algo={res['algorithm']}):")
                print(f"  Total        : {res['total_str']}")
                print(f"  Compressible : {res['compressible_str']} ({res['compressible_files']} files)")
                print(f"  Skipped      : {res['skipped_str']} ({res['skipped_files']} already-compressed files)")
                print(f"  Recommended  : {'YES' if res['worth_compressing'] else 'LOW GAIN'}")
            else:
                print(f"[EXECUTED] Compressed {res['path']} with {res['algorithm'].upper()}.")
                for line in res.get("summary", []):
                    print(f"  {line}")
        return 0

    if args.command == "radar":
        drvs = [x.strip() for x in re.split(r"[,;\s]+", args.drives.strip()) if x.strip()] if args.drives and args.drives.strip() else None
        res = scan_radar(drives=drvs, min_size_mb=args.min_size_mb, top_n=args.top)
        if args.json:
            _emit_json(res)
        else:
            print(f"Large File Radar (scanned {res.get('scanned_files', res['count'])} files, top {res['count']} >= {args.min_size_mb}MB):")
            max_sz = max((r["size_bytes"] for r in res["items"]), default=1)
            for r in res["items"]:
                bar = render_bar(r["size_bytes"] / max(max_sz, 1), width=12)
                print(f"  [{bar}] {r['size_str']}  [{r['category']:<17}]  {r['path']}")
        return 0

    if args.command == "installers":
        res = scan_installers(
            paths=args.paths or None,
            min_size_mb=args.min_size_mb,
            min_age_days=args.days,
            execute=args.execute,
        )
        if args.json:
            _emit_json(res)
        else:
            mode = "DRY-RUN" if res["dry_run"] else "EXECUTED"
            print(f"[{mode}] Leftover Installers ({res['count']} files, {res['total_str']}):")
            for h in res["hits"]:
                print(f"  - {h['size_str']}  ({h['age_days']:5.1f}d)  {h['path']}")
        return 0

    if args.command == "dedupe":
        res = find_duplicates(args.path, min_size_mb=args.min_size_mb, max_groups=args.max_groups)
        if args.json:
            _emit_json(res)
        else:
            if not res.get("ok"):
                print(f"Error: {res.get('error')}")
                return 1
            print(
                f"Duplicates in {res['root']}: {res['group_count']} groups | "
                f"Reclaimable waste: {res['total_wasted_str']} (scanned {res['scanned_files']} files)"
            )
            for idx, g in enumerate(res["groups"], 1):
                print(f"\n  Group #{idx} — {g['copies']}x {g['file_size_str']} (waste: {g['wasted_str']}, blake2b:{g['blake2b']})")
                for fp in g["files"]:
                    print(f"    - {fp}")
        return 0

    if args.command == "similar":
        res = find_similar_media(
            args.path,
            kind=args.kind,
            min_size_kb=args.min_size_kb,
            max_difference=args.max_diff,
            tolerance=args.tolerance,
            max_groups=args.max_groups,
            html_report=args.html,
            out_path=args.out,
            open_browser=args.open_browser,
        )
        if args.json:
            _emit_json(res)
        else:
            if not res.get("ok"):
                print(f"Error: {res.get('error')}")
                return 1
            print(
                f"[READ-ONLY] Similar {res['kind']}s in {res['root']}: {res['group_count']} groups | "
                f"Est. reclaimable: {res['total_reclaimable_str']} ({res['elapsed_sec']}s)"
            )
            print("Note: Visual review required — AI variations / product colorways may look similar.")
            for idx, g in enumerate(res["groups"], 1):
                print(f"\n  Group #{idx} — {g['count']} items (est. reclaimable: {g['reclaimable_str']})")
                for f in g["files"]:
                    res_part = f" {f['resolution']}" if f.get("resolution") else ""
                    print(f"    - [{f['format']}{res_part}] {f['size_str']}  {f['path']}")
            if res.get("report_path"):
                print(f"\nHTML preview report: {res['report_path']}")
        return 0

    if args.command == "recycle":
        res = safe_recycle(args.path, reason=args.reason, write_memo=not args.no_memo, dry_run=args.dry_run)
        if args.json:
            _emit_json(res)
        else:
            if res.get("ok"):
                print(res.get("message", "Recycled successfully."))
            else:
                print(f"Failed: {res.get('error')}")
        return 0 if res.get("ok") else 1

    if args.command == "whitelist":
        if args.action == "add":
            if not args.path:
                print("Error: specify a path to add.")
                return 1
            wl = add_to_whitelist(args.path)
        elif args.action == "remove":
            if not args.path:
                print("Error: specify a path to remove.")
                return 1
            wl = remove_from_whitelist(args.path)
        else:
            wl = load_whitelist()
        if args.json:
            _emit_json(wl)
        else:
            print(f"Protected Whitelist ({len(wl)} entries):")
            for item in wl:
                print(f"  - {item}")
        return 0

    if args.command == "history":
        records = read_history(limit=args.limit)
        if args.json:
            _emit_json(records)
        else:
            print(f"Audit History (last {len(records)} events):")
            for rec in records:
                print(f"  [{rec['timestamp']}] {rec['event']:<15} {rec['summary']}")
        return 0

    if args.command == "compact-vhdx":
        res = compact_vhdx(
            vhdx_path=args.path,
            execute=args.execute,
            shutdown_wsl=not args.no_shutdown,
        )
        if args.json:
            _emit_json(res)
        else:
            if not res.get("ok"):
                print(f"Error: {res.get('error')}")
                return 1
            if res.get("mode") == "discover":
                print(f"Discovered {res['count']} VHDX images (Total: {res['total_str']}):")
                for v in res["vhdx_files"]:
                    print(f"  - [{v['kind']:<7}] {v['size_str']}  {v['path']}")
            elif res.get("dry_run"):
                print(f"[DRY-RUN] Ready to compact {res['path']} ({res['size_str']})")
                print("Diskpart fallback script:\n" + res["diskpart_script"])
                print("Run as Administrator with `--execute` to reclaim physical space.")
            else:
                print(f"[EXECUTED] Compacted via {res['method']}: saved {res['saved_str']}")
        return 0

    if args.command == "treemap":
        res = generate_treemap_html(
            args.path,
            output_path=args.out,
            max_depth=args.max_depth,
            workers=args.workers,
            open_browser=args.open_browser,
        )
        if args.json:
            _emit_json(res)
        else:
            if not res.get("ok"):
                print(f"Error: {res.get('error')}")
                return 1
            print(
                f"Treemap generated in {res['elapsed_sec']}s ({res['workers']} threads) | "
                f"Total: {res['total_str']} ({res['total_files']:,} files)"
            )
            print(f"Report: {res['output_path']}")
        return 0

    if args.command == "gui":
        from .gui import launch_gui

        return launch_gui(
            port=args.port,
            open_window=not args.no_browser,
            auto_shutdown=not args.no_browser,
        )

    return 0
