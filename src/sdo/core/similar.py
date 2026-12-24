"""Read-only perceptual similar image/video scanner with offline HTML preview.

Safety by design:
- Never deletes, moves, or modifies any file (always delegates to Czkawka with ``-D NONE``).
- Emits an offline side-by-side HTML comparison report with thumbnails, resolution,
  file size, and format badges so a human can visually review matches before acting.
"""

from __future__ import annotations

import html
import os
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..config import get_sdo_home
from .external_engines import czkawka_similar_media, find_czkawka_cli

MAX_SIMILAR_REPORTS = 10


def _reports_dir() -> Path:
    d = get_sdo_home() / "reports"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _prune_old_reports(directory: Path, max_keep: int = MAX_SIMILAR_REPORTS) -> None:
    files = sorted(directory.glob("similar_*.html"), key=lambda p: p.stat().st_mtime, reverse=True)
    for stale in files[max_keep:]:
        try:
            stale.unlink(missing_ok=True)
        except OSError:
            pass


def _file_uri(path_str: str) -> str:
    try:
        return Path(os.path.abspath(path_str)).as_uri()
    except ValueError:
        return ""


def render_similar_html(result: Dict[str, Any]) -> str:
    """Render a self-contained dark-mode HTML comparison report for similar media."""
    kind = str(result.get("kind") or "image")
    root = html.escape(str(result.get("root") or ""))
    group_count = int(result.get("group_count") or 0)
    reclaimable = html.escape(str(result.get("total_reclaimable_str") or "0 B"))
    elapsed = result.get("elapsed_sec", 0)
    groups: List[Dict[str, Any]] = list(result.get("groups") or [])
    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    cards_html: List[str] = []
    if not groups:
        cards_html.append('<div class="empty">No similar media groups found under current thresholds.</div>')
    else:
        for idx, g in enumerate(groups, 1):
            items_html: List[str] = []
            for pos, f in enumerate(g.get("files") or []):
                fp = str(f.get("path") or "")
                uri = html.escape(_file_uri(fp), quote=True)
                esc_fp = html.escape(fp)
                esc_name = html.escape(str(f.get("name") or os.path.basename(fp)))
                esc_size = html.escape(str(f.get("size_str") or ""))
                esc_fmt = html.escape(str(f.get("format") or "FILE"))
                esc_res = html.escape(str(f.get("resolution") or ""))
                esc_sim = html.escape(str(f.get("similarity") or ""))

                if kind == "video":
                    media_tag = f'<video src="{uri}" controls preload="metadata"></video>'
                else:
                    media_tag = f'<img src="{uri}" loading="lazy" alt="{esc_name}" />'

                badges = [f'<span class="badge fmt">{esc_fmt}</span>', f'<span class="badge size">{esc_size}</span>']
                if esc_res:
                    badges.append(f'<span class="badge res">{esc_res}</span>')
                if esc_sim:
                    badges.append(f'<span class="badge sim">{esc_sim}</span>')
                if pos == 0:
                    badges.append('<span class="badge best">Largest</span>')

                items_html.append(
                    f"""
                    <div class="item{' best-item' if pos == 0 else ''}">
                      <div class="thumb">{media_tag}</div>
                      <div class="badges">{''.join(badges)}</div>
                      <div class="fname" title="{esc_fp}">{esc_name}</div>
                      <div class="fpath">{esc_fp}</div>
                      <button class="copy-btn" data-path="{esc_fp}" onclick="copyPath(this)">Copy path</button>
                    </div>
                    """
                )
            cards_html.append(
                f"""
                <section class="group">
                  <div class="group-head">
                    <span class="gtitle">Group #{idx}</span>
                    <span class="gmeta">{int(g.get('count') or 0)} items &middot; est. reclaimable {html.escape(str(g.get('reclaimable_str') or '0 B'))}</span>
                  </div>
                  <div class="grid">{''.join(items_html)}</div>
                </section>
                """
            )

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>SDO Similar {html.escape(kind.title())} Report (Read-Only)</title>
<style>
  :root {{
    --bg: #0e1116; --card: #161b22; --border: #2a313c;
    --text: #e6edf3; --muted: #8b949e; --accent: #58a6ff;
    --warn-bg: #2d2208; --warn-bd: #9e6a03; --warn-tx: #f2cc60;
    --best: #238636;
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; background: var(--bg); color: var(--text); padding: 24px; }}
  header {{ max-width: 1400px; margin: 0 auto 18px; }}
  h1 {{ margin: 0 0 8px; font-size: 22px; }}
  .stats {{ color: var(--muted); font-size: 13px; }}
  .warn {{ margin-top: 12px; padding: 10px 14px; border-radius: 8px; background: var(--warn-bg); border: 1px solid var(--warn-bd); color: var(--warn-tx); font-size: 13px; }}
  main {{ max-width: 1400px; margin: 0 auto; display: flex; flex-direction: column; gap: 16px; }}
  .group {{ background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 14px; }}
  .group-head {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; }}
  .gtitle {{ font-weight: 600; font-size: 15px; }}
  .gmeta {{ color: var(--muted); font-size: 12px; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 12px; }}
  .item {{ background: #0d1117; border: 1px solid var(--border); border-radius: 8px; padding: 10px; display: flex; flex-direction: column; gap: 8px; }}
  .item.best-item {{ border-color: var(--best); }}
  .thumb {{ width: 100%; height: 180px; background: #010409; border-radius: 6px; overflow: hidden; display: flex; align-items: center; justify-content: center; }}
  .thumb img, .thumb video {{ max-width: 100%; max-height: 100%; object-fit: contain; }}
  .badges {{ display: flex; flex-wrap: wrap; gap: 5px; }}
  .badge {{ font-size: 11px; padding: 2px 6px; border-radius: 4px; background: #21262d; color: var(--text); }}
  .badge.fmt {{ background: #1f3a5f; color: #79c0ff; }}
  .badge.best {{ background: #123c20; color: #7ee787; }}
  .fname {{ font-size: 13px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
  .fpath {{ font-size: 11px; color: var(--muted); word-break: break-all; line-height: 1.35; }}
  .copy-btn {{ margin-top: auto; background: #21262d; color: var(--text); border: 1px solid var(--border); border-radius: 6px; padding: 6px 8px; cursor: pointer; font-size: 12px; }}
  .copy-btn:hover {{ border-color: var(--accent); color: var(--accent); }}
  .empty {{ padding: 40px; text-align: center; color: var(--muted); background: var(--card); border: 1px solid var(--border); border-radius: 10px; }}
</style>
</head>
<body>
<header>
  <h1>SDO Similar {html.escape(kind.title())} Comparison (Read-Only)</h1>
  <div class="stats">Root: {root} &middot; Groups: {group_count} &middot; Est. reclaimable: {reclaimable} &middot; Scan: {elapsed}s &middot; Generated: {generated_at}</div>
  <div class="warn">只读预览：本工具不会删除或移动任何文件。AI 套图、多色/多角度商品图、裁剪版或去水印 WebP 极易被感知哈希判为相似，请人工核对后再手动移入回收站。</div>
</header>
<main>
  {''.join(cards_html)}
</main>
<script>
function copyPath(btn) {{
  const p = btn.getAttribute('data-path') || '';
  navigator.clipboard.writeText(p).then(() => {{
    const old = btn.textContent;
    btn.textContent = 'Copied!';
    setTimeout(() => btn.textContent = old, 1200);
  }});
}}
</script>
</body>
</html>
"""


def find_similar_media(
    root_path: str | Path,
    kind: str = "image",
    min_size_kb: float = 16.0,
    max_difference: int = 5,
    tolerance: int = 10,
    max_groups: int = 50,
    html_report: bool = False,
    out_path: Optional[str | Path] = None,
    open_browser: bool = False,
) -> Dict[str, Any]:
    """Run read-only perceptual similarity scan via Czkawka and optionally emit HTML report."""
    if not find_czkawka_cli():
        return {
            "ok": False,
            "read_only": True,
            "error": "Czkawka CLI is required for perceptual similar media detection (`sdo engines`).",
        }
    abs_root = os.path.abspath(str(root_path))
    if not os.path.isdir(abs_root):
        return {"ok": False, "read_only": True, "error": f"Directory not found: {abs_root}"}

    min_bytes = max(1, int(min_size_kb * 1024))
    res = czkawka_similar_media(
        abs_root,
        kind=kind,
        min_size_bytes=min_bytes,
        max_difference=max_difference,
        tolerance=tolerance,
        max_groups=max_groups,
    )
    if res is None:
        return {"ok": False, "read_only": True, "error": "Czkawka similar scan failed or timed out."}

    if html_report or out_path or open_browser:
        html_doc = render_similar_html(res)
        if out_path:
            target = Path(os.path.abspath(str(out_path)))
            target.parent.mkdir(parents=True, exist_ok=True)
        else:
            rdir = _reports_dir()
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            target = rdir / f"similar_{kind}_{ts}.html"
            _prune_old_reports(rdir, MAX_SIMILAR_REPORTS - 1)
        target.write_text(html_doc, encoding="utf-8")
        res["report_path"] = str(target)
        if open_browser:
            webbrowser.open(target.as_uri())

    return res
