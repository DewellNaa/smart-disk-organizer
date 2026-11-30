"""Optional privacy-first local AI fallback classifier (Ollama / OpenAI-compatible).

Zero third-party dependencies (stdlib urllib only).
Sends ONLY file/folder metadata (name, type, extension) — never file contents.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional


def classify_unclassified_with_ai(
    items: List[Dict[str, Any]],
    taxonomy: Dict[str, Dict[str, Any]],
    base_url: str = "http://127.0.0.1:11434/v1",
    model: str = "gemma3:4b",
    api_key: Optional[str] = None,
    timeout: int = 30,
) -> Dict[str, str]:
    """Ask a local Ollama or OpenAI-compatible LLM to map unclassified names to taxonomy buckets.

    Returns a mapping `{item_name: category_name}` restricted strictly to valid taxonomy keys.
    """
    if not items:
        return {}

    valid_categories = list(taxonomy.keys())
    cat_lines = [f"- {k}: {v.get('desc', '')}" for k, v in taxonomy.items()]
    item_meta = [
        {
            "name": it["name"],
            "type": "directory" if it.get("is_dir") else "file",
            "ext": "" if it.get("is_dir") else os.path.splitext(it["name"])[1].lower(),
        }
        for it in items
    ]

    system_prompt = (
        "You are a Windows disk organizer. Classify each file/folder strictly by its metadata "
        "into one of the allowed PARA categories, or 'UNCLASSIFIED' if unsure. "
        "Return ONLY a valid JSON object mapping exact item names to category names."
    )
    user_prompt = (
        "Allowed categories:\n"
        + "\n".join(cat_lines)
        + "\n\nItems to classify:\n"
        + json.dumps(item_meta, ensure_ascii=False)
    )

    endpoint = base_url.rstrip("/")
    if not endpoint.endswith("/chat/completions"):
        endpoint = f"{endpoint}/chat/completions"

    payload = {
        "model": model,
        "temperature": 0.0,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }

    headers = {"Content-Type": "application/json"}
    token = api_key or os.environ.get("SDO_AI_API_KEY") or os.environ.get("OPENAI_API_KEY")
    if token:
        headers["Authorization"] = f"Bearer {token}"

    req = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(f"AI classifier request failed ({endpoint}): {exc}") from exc

    data = json.loads(raw)
    content = data["choices"][0]["message"]["content"].strip()
    # Strip optional markdown code fences if a local model emits them
    if content.startswith("```"):
        lines = [ln for ln in content.splitlines() if not ln.strip().startswith("```")]
        content = "\n".join(lines).strip()

    parsed = json.loads(content)
    if not isinstance(parsed, dict):
        return {}

    valid_set = set(valid_categories)
    return {
        str(name): str(cat)
        for name, cat in parsed.items()
        if str(cat) in valid_set
    }
