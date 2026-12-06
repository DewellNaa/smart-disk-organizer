"""Multi-threaded directory tree scanner & offline interactive HTML5 Squarified Treemap.

Zero third-party dependencies — generates a single self-contained HTML file inspired by WizTree,
with click-to-zoom drill-down, breadcrumb navigation, hover details, and one-click `sdo` commands.
"""

from __future__ import annotations

import concurrent.futures
import datetime
import html
import json
import os
import time
import webbrowser
from pathlib import Path
from typing import Any, Dict, List, Optional

from .radar import categorize_file
from .system import (
    SYSTEM_EXCLUDED_DIRS,
    format_size,
    get_sdo_home,
    is_junction_or_reparse,
    is_offline_cloud_file,
)


MAX_TREEMAP_REPORTS = 10


def _scan_subtree(
    path: str,
    depth: int,
    max_depth: int,
    max_children: int,
) -> Dict[str, Any]:
    """Recursively scan a subtree and return a compact treemap node."""
    name = os.path.basename(path) or path
    total_size = 0
    file_count = 0
    dir_children: List[Dict[str, Any]] = []
    file_children: List[Dict[str, Any]] = []

    try:
        with os.scandir(path) as it:
            for entry in it:
                try:
                    if is_junction_or_reparse(entry) or is_offline_cloud_file(entry):
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if entry.name.lower() in SYSTEM_EXCLUDED_DIRS:
                            continue
                        if depth < max_depth:
                            child = _scan_subtree(entry.path, depth + 1, max_depth, max_children)
                            total_size += child["size"]
                            file_count += child["files"]
                            if child["size"] > 0:
                                dir_children.append(child)
                        else:
                            # Beyond max_depth, still sum exact size quickly without keeping child nodes
                            sub_sz, sub_cnt = _fast_size_and_count(entry.path)
                            total_size += sub_sz
                            file_count += sub_cnt
                            if sub_sz > 0:
                                dir_children.append(
                                    {
                                        "name": entry.name,
                                        "path": entry.path,
                                        "size": sub_sz,
                                        "files": sub_cnt,
                                        "is_dir": True,
                                        "category": "Folder",
                                        "children": [],
                                    }
                                )
                    elif entry.is_file(follow_symlinks=False):
                        sz = entry.stat(follow_symlinks=False).st_size
                        total_size += sz
                        file_count += 1
                        if sz > 0:
                            file_children.append(
                                {
                                    "name": entry.name,
                                    "path": entry.path,
                                    "size": sz,
                                    "files": 1,
                                    "is_dir": False,
                                    "category": categorize_file(entry.name),
                                }
                            )
                except Exception:
                    pass
    except Exception:
        pass

    combined = dir_children + file_children
    combined.sort(key=lambda x: x["size"], reverse=True)

    if len(combined) > max_children:
        kept = combined[:max_children]
        rest = combined[max_children:]
        other_size = sum(x["size"] for x in rest)
        other_files = sum(x["files"] for x in rest)
        if other_size > 0:
            kept.append(
                {
                    "name": f"[{len(rest)} smaller items]",
                    "path": path,
                    "size": other_size,
                    "files": other_files,
                    "is_dir": False,
                    "category": "Other",
                }
            )
        combined = kept

    return {
        "name": name,
        "path": path,
        "size": total_size,
        "files": file_count,
        "is_dir": True,
        "category": "Folder",
        "children": combined,
    }


def _fast_size_and_count(path: str) -> tuple[int, int]:
    total = 0
    count = 0
    stack = [path]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    try:
                        if is_junction_or_reparse(entry) or is_offline_cloud_file(entry):
                            continue
                        if entry.is_file(follow_symlinks=False):
                            total += entry.stat(follow_symlinks=False).st_size
                            count += 1
                        elif entry.is_dir(follow_symlinks=False):
                            if entry.name.lower() not in SYSTEM_EXCLUDED_DIRS:
                                stack.append(entry.path)
                    except Exception:
                        pass
        except Exception:
            pass
    return total, count


def scan_tree_concurrent(
    root_path: str | Path,
    max_depth: int = 4,
    max_children: int = 40,
    workers: Optional[int] = None,
) -> Dict[str, Any]:
    """Scan a directory or drive concurrently across top-level folders using ThreadPoolExecutor."""
    t0 = time.perf_counter()
    abs_root = os.path.abspath(str(root_path))
    if not os.path.isdir(abs_root):
        return {"ok": False, "error": f"Directory not found: {abs_root}"}

    max_workers = workers or min(16, (os.cpu_count() or 4) * 2)
    top_dirs: List[str] = []
    top_files: List[Dict[str, Any]] = []
    total_size = 0
    total_files = 0

    try:
        with os.scandir(abs_root) as it:
            for entry in it:
                try:
                    if is_junction_or_reparse(entry) or is_offline_cloud_file(entry):
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if entry.name.lower() in SYSTEM_EXCLUDED_DIRS:
                            continue
                        top_dirs.append(entry.path)
                    elif entry.is_file(follow_symlinks=False):
                        sz = entry.stat(follow_symlinks=False).st_size
                        total_size += sz
                        total_files += 1
                        if sz > 0:
                            top_files.append(
                                {
                                    "name": entry.name,
                                    "path": entry.path,
                                    "size": sz,
                                    "files": 1,
                                    "is_dir": False,
                                    "category": categorize_file(entry.name),
                                }
                            )
                except Exception:
                    pass
    except Exception as exc:
        return {"ok": False, "error": f"Failed to scan {abs_root}: {exc}"}

    dir_nodes: List[Dict[str, Any]] = []
    if top_dirs:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
            futures = [
                pool.submit(_scan_subtree, d, 1, max_depth, max_children)
                for d in top_dirs
            ]
            for fut in concurrent.futures.as_completed(futures):
                node = fut.result()
                total_size += node["size"]
                total_files += node["files"]
                if node["size"] > 0:
                    dir_nodes.append(node)

    combined = dir_nodes + top_files
    combined.sort(key=lambda x: x["size"], reverse=True)
    if len(combined) > max_children:
        kept = combined[:max_children]
        rest = combined[max_children:]
        kept.append(
            {
                "name": f"[{len(rest)} smaller items]",
                "path": abs_root,
                "size": sum(x["size"] for x in rest),
                "files": sum(x["files"] for x in rest),
                "is_dir": False,
                "category": "Other",
            }
        )
        combined = kept

    elapsed = round(time.perf_counter() - t0, 2)
    tree = {
        "name": os.path.basename(abs_root) or abs_root,
        "path": abs_root,
        "size": total_size,
        "files": total_files,
        "is_dir": True,
        "category": "Folder",
        "children": combined,
    }
    return {
        "ok": True,
        "root": abs_root,
        "total_bytes": total_size,
        "total_str": format_size(total_size),
        "total_files": total_files,
        "elapsed_sec": elapsed,
        "workers": max_workers,
        "tree": tree,
    }


_HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>SDO Treemap — __TITLE__</title>
<style>
  :root {
    --bg: #0d1117; --panel: #161b22; --border: #30363d;
    --text: #e6edf3; --muted: #8b949e; --accent: #58a6ff;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body {
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    background: var(--bg); color: var(--text); height: 100vh; display: flex; flex-direction: column; overflow: hidden;
  }
  header {
    padding: 12px 18px; background: var(--panel); border-bottom: 1px solid var(--border);
    display: flex; align-items: center; justify-content: space-between; gap: 16px;
  }
  .brand { font-weight: 700; font-size: 15px; display: flex; align-items: center; gap: 8px; }
  .badge { font-size: 11px; padding: 2px 7px; border-radius: 999px; background: #1f6feb33; color: var(--accent); border: 1px solid #1f6feb66; }
  .meta { font-size: 12px; color: var(--muted); }
  .breadcrumbs {
    padding: 8px 18px; background: #11161d; border-bottom: 1px solid var(--border);
    display: flex; align-items: center; flex-wrap: wrap; gap: 6px; font-size: 13px;
  }
  .crumb { cursor: pointer; color: var(--accent); padding: 2px 6px; border-radius: 4px; }
  .crumb:hover { background: #1f6feb22; }
  .crumb.active { color: var(--text); font-weight: 600; cursor: default; }
  .sep { color: var(--muted); }
  main { flex: 1; display: grid; grid-template-columns: 1fr 380px; min-height: 0; }
  #canvas-wrap { position: relative; overflow: hidden; padding: 10px; }
  #treemap { position: relative; width: 100%; height: 100%; border-radius: 8px; overflow: hidden; background: #090c10; }
  .tile {
    position: absolute; border: 1px solid rgba(13,17,23,0.85); overflow: hidden;
    padding: 4px 6px; transition: filter 0.12s ease; user-select: none;
  }
  .tile.clickable { cursor: pointer; }
  .tile:hover { filter: brightness(1.18); z-index: 5; border-color: #ffffff88; }
  .tile-label { font-size: 12px; font-weight: 600; color: #fff; text-shadow: 0 1px 2px rgba(0,0,0,0.8); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .tile-size { font-size: 11px; color: rgba(255,255,255,0.85); text-shadow: 0 1px 2px rgba(0,0,0,0.8); }
  aside {
    background: var(--panel); border-left: 1px solid var(--border);
    display: flex; flex-direction: column; min-height: 0;
  }
  .aside-head { padding: 12px 14px; border-bottom: 1px solid var(--border); font-size: 13px; font-weight: 600; display: flex; justify-content: space-between; }
  .list { flex: 1; overflow-y: auto; padding: 8px; display: flex; flex-direction: column; gap: 6px; }
  .row {
    background: #0d1117; border: 1px solid var(--border); border-radius: 6px; padding: 8px 10px;
    display: flex; flex-direction: column; gap: 4px;
  }
  .row-top { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
  .row-name { font-size: 12.5px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; cursor: pointer; }
  .row-name:hover { color: var(--accent); }
  .row-sz { font-size: 12px; color: #7ee787; font-family: ui-monospace, monospace; white-space: nowrap; }
  .row-path { font-size: 11px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .row-actions { display: flex; gap: 6px; margin-top: 2px; }
  .btn {
    font-size: 11px; padding: 2px 7px; border-radius: 4px; border: 1px solid var(--border);
    background: #21262d; color: var(--text); cursor: pointer;
  }
  .btn:hover { border-color: var(--accent); color: var(--accent); }
  #tooltip {
    position: fixed; pointer-events: none; z-index: 100; display: none;
    background: rgba(22,27,34,0.96); border: 1px solid var(--border); border-radius: 6px;
    padding: 8px 10px; font-size: 12px; max-width: 420px; box-shadow: 0 8px 24px rgba(0,0,0,0.5);
  }
  #toast {
    position: fixed; bottom: 16px; right: 16px; background: #238636; color: #fff;
    padding: 8px 14px; border-radius: 6px; font-size: 12px; display: none; z-index: 200;
  }
</style>
</head>
<body>
<header>
  <div class="brand">Smart Disk Organizer <span class="badge">Treemap v2.2</span></div>
  <div class="meta" id="meta-info"></div>
</header>
<div class="breadcrumbs" id="breadcrumbs"></div>
<main>
  <div id="canvas-wrap"><div id="treemap"></div></div>
  <aside>
    <div class="aside-head"><span>Top Items in Current View</span><span id="aside-total" style="color:#7ee787"></span></div>
    <div class="list" id="item-list"></div>
  </aside>
</main>
<div id="tooltip"></div>
<div id="toast">Command copied to clipboard</div>

<script>
const REPORT = __REPORT_JSON__;
const COLORS = {
  "Folder": "#1f6feb",
  "VirtualDisk": "#d29922",
  "Installer/Archive": "#8957e5",
  "Media": "#db61a2",
  "AI-Model": "#f78166",
  "Dump/Log": "#6e7681",
  "Database": "#2ea043",
  "Other": "#388bfd"
};
const FOLDER_PALETTE = ["#1f6feb","#238636","#8957e5","#9e6a03","#bf4b8a","#1b7c83","#a371f7","#2ea043","#388bfd","#d29922"];

let stack = [REPORT.tree];

function fmtSize(b) {
  if (b >= 1073741824) return (b / 1073741824).toFixed(2) + " GB";
  if (b >= 1048576) return (b / 1048576).toFixed(1) + " MB";
  if (b >= 1024) return (b / 1024).toFixed(1) + " KB";
  return b + " B";
}

function squarify(items, x, y, w, h) {
  const rects = [];
  const total = items.reduce((s, it) => s + it.size, 0);
  if (total <= 0 || w <= 0 || h <= 0) return rects;

  let rem = items.map((it, idx) => ({ ...it, _idx: idx, area: (it.size / total) * w * h }));
  let cx = x, cy = y, cw = w, ch = h;

  while (rem.length > 0) {
    const shortSide = Math.min(cw, ch);
    let row = [rem[0]];
    let rowArea = rem[0].area;
    let i = 1;

    const worst = (arr, sumArea, side) => {
      const s2 = side * side;
      let maxA = 0, minA = Infinity;
      for (const a of arr) { if (a.area > maxA) maxA = a.area; if (a.area < minA) minA = a.area; }
      return Math.max((s2 * maxA) / (sumArea * sumArea), (sumArea * sumArea) / (s2 * minA));
    };

    while (i < rem.length) {
      const next = rem[i];
      if (worst(row.concat(next), rowArea + next.area, shortSide) <= worst(row, rowArea, shortSide)) {
        row.push(next);
        rowArea += next.area;
        i++;
      } else break;
    }

    if (cw >= ch) {
      const rw = rowArea / ch;
      let ry = cy;
      for (const item of row) {
        const rh = item.area / rw;
        rects.push({ item, x: cx, y: ry, w: rw, h: rh });
        ry += rh;
      }
      cx += rw; cw -= rw;
    } else {
      const rh = rowArea / cw;
      let rx = cx;
      for (const item of row) {
        const rw = item.area / rh;
        rects.push({ item, x: rx, y: cy, w: rw, h: rh });
        rx += rw;
      }
      cy += rh; ch -= rh;
    }
    rem = rem.slice(i);
  }
  return rects;
}

function copyCmd(cmd) {
  navigator.clipboard.writeText(cmd).then(() => {
    const t = document.getElementById("toast");
    t.textContent = "Copied: " + cmd;
    t.style.display = "block";
    setTimeout(() => t.style.display = "none", 2200);
  });
}

function render() {
  const cur = stack[stack.length - 1];
  document.getElementById("meta-info").textContent =
    `Root: ${REPORT.root} | Total: ${REPORT.total_str} | Files: ${REPORT.total_files.toLocaleString()} | Scanned in ${REPORT.elapsed_sec}s (${REPORT.workers} threads)`;
  document.getElementById("aside-total").textContent = fmtSize(cur.size);

  const bc = document.getElementById("breadcrumbs");
  bc.innerHTML = "";
  stack.forEach((node, idx) => {
    if (idx > 0) { const s = document.createElement("span"); s.className = "sep"; s.textContent = "/"; bc.appendChild(s); }
    const el = document.createElement("span");
    el.className = "crumb" + (idx === stack.length - 1 ? " active" : "");
    el.textContent = node.name;
    if (idx < stack.length - 1) el.onclick = () => { stack = stack.slice(0, idx + 1); render(); };
    bc.appendChild(el);
  });

  const container = document.getElementById("treemap");
  container.innerHTML = "";
  const children = (cur.children || []).filter(c => c.size > 0);
  const rects = squarify(children, 0, 0, container.clientWidth, container.clientHeight);
  const tip = document.getElementById("tooltip");

  for (const r of rects) {
    const d = document.createElement("div");
    const canZoom = r.item.is_dir && r.item.children && r.item.children.length > 0;
    d.className = "tile" + (canZoom ? " clickable" : "");
    d.style.left = r.x + "px";
    d.style.top = r.y + "px";
    d.style.width = Math.max(0, r.w) + "px";
    d.style.height = Math.max(0, r.h) + "px";
    d.style.background = r.item.is_dir
      ? FOLDER_PALETTE[r.item._idx % FOLDER_PALETTE.length]
      : (COLORS[r.item.category] || COLORS.Other);

    if (r.w > 54 && r.h > 26) {
      d.innerHTML = `<div class="tile-label">${r.item.is_dir ? "📁 " : ""}${r.item.name}</div>` +
        (r.h > 42 ? `<div class="tile-size">${fmtSize(r.item.size)}</div>` : "");
    }
    if (canZoom) d.onclick = () => { stack.push(r.item); render(); };
    d.onmousemove = (e) => {
      const pct = cur.size > 0 ? ((r.item.size / cur.size) * 100).toFixed(1) : "0.0";
      tip.innerHTML = `<strong>${r.item.name}</strong><br/>` +
        `Size: ${fmtSize(r.item.size)} (${pct}%) · Files: ${r.item.files.toLocaleString()}<br/>` +
        `<span style="color:#8b949e">${r.item.path}</span>` +
        (canZoom ? `<br/><span style="color:#58a6ff">Click to drill down</span>` : "");
      tip.style.display = "block";
      tip.style.left = Math.min(window.innerWidth - 430, e.clientX + 14) + "px";
      tip.style.top = Math.min(window.innerHeight - 110, e.clientY + 14) + "px";
    };
    d.onmouseleave = () => { tip.style.display = "none"; };
    container.appendChild(d);
  }

  const list = document.getElementById("item-list");
  list.innerHTML = "";
  children.slice(0, 25).forEach(item => {
    const row = document.createElement("div");
    row.className = "row";
    const canZoom = item.is_dir && item.children && item.children.length > 0;
    const escapedPath = item.path.replace(/"/g, '\\"');
    row.innerHTML = `
      <div class="row-top">
        <span class="row-name" title="${item.name}">${item.is_dir ? "📁 " : "📄 "}${item.name}</span>
        <span class="row-sz">${fmtSize(item.size)}</span>
      </div>
      <div class="row-path" title="${item.path}">${item.path}</div>
      <div class="row-actions"></div>
    `;
    if (canZoom) row.querySelector(".row-name").onclick = () => { stack.push(item); render(); };
    const acts = row.querySelector(".row-actions");
    const addBtn = (label, cmd) => {
      const b = document.createElement("button");
      b.className = "btn"; b.textContent = label;
      b.onclick = () => copyCmd(cmd);
      acts.appendChild(b);
    };
    if (!item.name.startsWith("[")) {
      addBtn("Copy recycle", `sdo recycle "${escapedPath}"`);
      if (item.is_dir) {
        addBtn("Copy LZX", `sdo compress "${escapedPath}" --algo lzx --execute`);
        addBtn("Copy relocate", `sdo relocate "${escapedPath}" --execute`);
      }
    }
    list.appendChild(row);
  });
}

window.addEventListener("resize", render);
render();
</script>
</body>
</html>
"""


def generate_treemap_html(
    root_path: str | Path,
    output_path: Optional[str | Path] = None,
    max_depth: int = 4,
    max_children: int = 40,
    workers: Optional[int] = None,
    open_browser: bool = False,
) -> Dict[str, Any]:
    """Scan directory concurrently and emit an offline interactive HTML5 Treemap report."""
    report = scan_tree_concurrent(
        root_path,
        max_depth=max_depth,
        max_children=max_children,
        workers=workers,
    )
    if not report.get("ok"):
        return report

    if output_path is None:
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        out_dir = get_sdo_home() / "reports"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_file = out_dir / f"treemap_{ts}.html"
        if out_file.exists():
            seq = 1
            while (out_dir / f"treemap_{ts}_{seq}.html").exists():
                seq += 1
            out_file = out_dir / f"treemap_{ts}_{seq}.html"
    else:
        out_file = Path(output_path).resolve()
        out_file.parent.mkdir(parents=True, exist_ok=True)

    safe_json = json.dumps(report, ensure_ascii=False).replace("</", "<\\/")
    page = (
        _HTML_TEMPLATE
        .replace("__TITLE__", html.escape(report["root"]))
        .replace("__REPORT_JSON__", safe_json)
    )
    out_file.write_text(page, encoding="utf-8")

    if output_path is None:
        reports = sorted(
            out_dir.glob("treemap_*.html"),
            key=lambda p: (p.stat().st_mtime, p.name),
            reverse=True,
        )
        for stale in reports[MAX_TREEMAP_REPORTS:]:
            stale.unlink(missing_ok=True)

    if open_browser:
        try:
            webbrowser.open(out_file.as_uri())
        except Exception:
            pass

    return {
        "ok": True,
        "root": report["root"],
        "output_path": str(out_file),
        "total_bytes": report["total_bytes"],
        "total_str": report["total_str"],
        "total_files": report["total_files"],
        "elapsed_sec": report["elapsed_sec"],
        "workers": report["workers"],
    }
