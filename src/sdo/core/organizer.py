"""PARA + Johnny.Decimal drive organizer with NTFS Junction preservation & atomic rollback."""

from __future__ import annotations

import datetime
import json
import os
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..config import is_whitelisted, load_taxonomy_config, load_whitelist
from .ai_classifier import classify_unclassified_with_ai
from .system import (
    append_history,
    create_junction,
    get_ledger_dir,
    is_junction_or_reparse,
    remove_junction,
)


def _unique_destination(dest_path: str) -> str:
    """Collision-safe path resolver: appends _1, _2, ... instead of overwriting."""
    if not os.path.exists(dest_path):
        return dest_path
    base, ext = os.path.splitext(dest_path)
    if os.path.isdir(dest_path):
        base, ext = dest_path, ""
    idx = 1
    while True:
        candidate = f"{base}_{idx}{ext}"
        if not os.path.exists(candidate):
            return candidate
        idx += 1


def _is_active_download(name: str, active_exts: set[str]) -> bool:
    low = name.lower()
    return any(low.endswith(ext) for ext in active_exts)


def analyze_drive(
    drive: str = "D:",
    config_path: Optional[str] = None,
    use_ai: bool = False,
    ai_base_url: str = "http://127.0.0.1:11434/v1",
    ai_model: str = "gemma3:4b",
    ai_api_key: Optional[str] = None,
) -> Dict[str, Any]:
    """Scan drive root and build a non-destructive PARA + Johnny.Decimal classification plan."""
    cfg = load_taxonomy_config(config_path)
    taxonomy: Dict[str, Dict[str, Any]] = cfg["taxonomy"]
    protected_set: set[str] = cfg["protected_entities"]
    active_exts: set[str] = cfg["active_download_extensions"]
    wl = load_whitelist()

    root = drive.rstrip("\\/") + os.sep
    if not os.path.isdir(root):
        return {"ok": False, "error": f"Drive or directory not found: {root}"}

    plan: Dict[str, List[Dict[str, Any]]] = {cat: [] for cat in taxonomy}
    unclassified: List[Dict[str, Any]] = []
    skipped: List[Dict[str, Any]] = []

    for name in sorted(os.listdir(root)):
        full_path = os.path.join(root, name)
        low = name.lower()

        if low in protected_set or name.startswith("$"):
            skipped.append({"name": name, "reason": "system-protected"})
            continue
        if name in taxonomy:
            skipped.append({"name": name, "reason": "taxonomy-bucket"})
            continue
        if is_junction_or_reparse(full_path):
            skipped.append({"name": name, "reason": "existing-junction"})
            continue
        if is_whitelisted(full_path, wl):
            skipped.append({"name": name, "reason": "whitelisted"})
            continue
        if _is_active_download(name, active_exts):
            skipped.append({"name": name, "reason": "active-download"})
            continue

        matched_cat = None
        for cat, rule in taxonomy.items():
            for kw in rule.get("keywords", []):
                if kw.lower() in low:
                    matched_cat = cat
                    break
            if matched_cat:
                break

        item_info = {
            "name": name,
            "src": full_path,
            "is_dir": os.path.isdir(full_path),
        }
        if matched_cat:
            item_info["category"] = matched_cat
            item_info["junction_required"] = bool(taxonomy[matched_cat].get("junction_required", False)) and item_info["is_dir"]
            plan[matched_cat].append(item_info)
        else:
            unclassified.append(item_info)

    ai_classified_count = 0
    ai_warning: Optional[str] = None
    if use_ai and unclassified:
        try:
            ai_map = classify_unclassified_with_ai(
                unclassified,
                taxonomy,
                base_url=ai_base_url,
                model=ai_model,
                api_key=ai_api_key,
            )
            remaining: List[Dict[str, Any]] = []
            for item in unclassified:
                cat = ai_map.get(item["name"])
                if cat and cat in plan:
                    item["category"] = cat
                    item["junction_required"] = (
                        bool(taxonomy[cat].get("junction_required", False)) and item["is_dir"]
                    )
                    item["classified_by"] = "ai"
                    plan[cat].append(item)
                    ai_classified_count += 1
                else:
                    remaining.append(item)
            unclassified = remaining
        except Exception as exc:
            ai_warning = str(exc)

    return {
        "ok": True,
        "drive": root,
        "config_source": cfg["source"],
        "plan": plan,
        "unclassified": unclassified,
        "skipped": skipped,
        "planned_count": sum(len(v) for v in plan.values()),
        "ai_classified_count": ai_classified_count,
        "ai_warning": ai_warning,
    }


def organize_drive(
    drive: str = "D:",
    category_filter: Optional[str] = None,
    config_path: Optional[str] = None,
    execute: bool = False,
    use_ai: bool = False,
    ai_base_url: str = "http://127.0.0.1:11434/v1",
    ai_model: str = "gemma3:4b",
    ai_api_key: Optional[str] = None,
) -> Dict[str, Any]:
    """Execute (or dry-run) drive organization with Junction preservation and atomic ledger."""
    analysis = analyze_drive(
        drive=drive,
        config_path=config_path,
        use_ai=use_ai,
        ai_base_url=ai_base_url,
        ai_model=ai_model,
        ai_api_key=ai_api_key,
    )
    if not analysis.get("ok"):
        return analysis

    root = analysis["drive"]
    plan: Dict[str, List[Dict[str, Any]]] = analysis["plan"]

    selected_cats = [category_filter] if category_filter else list(plan.keys())
    operations: List[Dict[str, Any]] = []

    for cat in selected_cats:
        if cat not in plan:
            continue
        for item in plan[cat]:
            cat_dir = os.path.join(root, cat)
            dst = _unique_destination(os.path.join(cat_dir, item["name"]))
            operations.append(
                {
                    "category": cat,
                    "name": item["name"],
                    "src": item["src"],
                    "dst": dst,
                    "is_dir": item["is_dir"],
                    "junction_required": item["junction_required"],
                }
            )

    if not execute:
        return {
            "ok": True,
            "dry_run": True,
            "drive": root,
            "config_source": analysis["config_source"],
            "operations": operations,
            "count": len(operations),
        }

    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    ledger_path = get_ledger_dir() / f"organize_ledger_{ts}.json"
    ledger: Dict[str, Any] = {
        "version": "2.0",
        "timestamp": datetime.datetime.now().isoformat(timespec="seconds"),
        "drive": root,
        "records": [],
    }

    succeeded = 0
    failed = 0

    for op in operations:
        os.makedirs(os.path.dirname(op["dst"]), exist_ok=True)
        try:
            shutil.move(op["src"], op["dst"])
            junction_created = False
            junction_msg = ""
            if op["junction_required"]:
                ok_j, junction_msg = create_junction(op["src"], op["dst"])
                junction_created = ok_j
                if not ok_j:
                    # Roll back immediately if junction creation fails
                    shutil.move(op["dst"], op["src"])
                    raise RuntimeError(f"Junction creation failed: {junction_msg}")

            record = {
                "status": "ok",
                "category": op["category"],
                "src": op["src"],
                "dst": op["dst"],
                "junction_created": junction_created,
            }
            ledger["records"].append(record)
            succeeded += 1
        except Exception as exc:
            ledger["records"].append(
                {
                    "status": "error",
                    "category": op["category"],
                    "src": op["src"],
                    "dst": op["dst"],
                    "error": str(exc),
                }
            )
            failed += 1

    ledger_path.write_text(json.dumps(ledger, indent=2, ensure_ascii=False), encoding="utf-8")
    append_history(
        "organize",
        f"Organized {succeeded} items on {root} ({failed} failed)",
        {"drive": root, "ledger": str(ledger_path), "succeeded": succeeded, "failed": failed},
    )

    return {
        "ok": failed == 0,
        "dry_run": False,
        "drive": root,
        "ledger_path": str(ledger_path),
        "succeeded": succeeded,
        "failed": failed,
        "records": ledger["records"],
    }


def rollback_ledger(ledger_path: str | Path) -> Dict[str, Any]:
    """Atomically revert an organization session using its JSON ledger."""
    lp = Path(ledger_path)
    if not lp.exists():
        return {"ok": False, "error": f"Ledger not found: {lp}"}

    ledger = json.loads(lp.read_text(encoding="utf-8"))
    records = [r for r in ledger.get("records", []) if r.get("status") == "ok"]

    reverted = 0
    errors: List[Dict[str, str]] = []

    for rec in reversed(records):
        src = rec["src"]
        dst = rec["dst"]
        try:
            if rec.get("junction_created") and is_junction_or_reparse(src):
                ok_rm, msg = remove_junction(src)
                if not ok_rm:
                    raise RuntimeError(f"Failed to remove junction {src}: {msg}")
            if os.path.exists(dst):
                shutil.move(dst, src)
            reverted += 1
        except Exception as exc:
            errors.append({"src": src, "dst": dst, "error": str(exc)})

    append_history(
        "rollback",
        f"Rolled back {reverted} items from {lp.name}",
        {"ledger": str(lp), "reverted": reverted, "errors": len(errors)},
    )
    return {
        "ok": len(errors) == 0,
        "ledger": str(lp),
        "reverted": reverted,
        "errors": errors,
    }
