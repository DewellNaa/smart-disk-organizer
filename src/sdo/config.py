"""Configuration, taxonomy rules, and whitelist management."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from .core.system import get_sdo_home

DEFAULT_PROTECTED_ENTITIES: Set[str] = {
    "$recycle.bin",
    "system volume information",
    "recovery",
    "windowsapps",
    "wpsystem",
    "pagefile.sys",
    "hiberfil.sys",
    "swapfile.sys",
    "dumpstack.log",
    "msocache",
    "config.msi",
    "deliveryoptimization",
    "windows",
    "program files",
    "program files (x86)",
    "programdata",
    "users",
}

DEFAULT_ACTIVE_DOWNLOAD_EXTS: Set[str] = {
    ".crdownload",
    ".part",
    ".partial",
    ".tmp",
    ".download",
    ".bc!",
    ".!ut",
    ".aria2",
}

DEFAULT_TAXONOMY: Dict[str, Dict[str, Any]] = {
    "00_System_Relocated": {
        "desc": "Relocated system AppData and browser profile storage",
        "keywords": ["appdata_relocated", "chromeuserdata", "edgedata", "browser_profiles", "wsl_distros"],
        "junction_required": True,
    },
    "01_Workspaces": {
        "desc": "Code repositories, dev sandboxes, and engineering projects",
        "keywords": ["workspace", "workspaces", "projects", "repos", "github", "gitlab", "dev", "src", "sandbox", "scratch"],
        "junction_required": True,
    },
    "02_Documents_Vault": {
        "desc": "Business assets, notes, knowledge vaults, and personal archives",
        "keywords": ["documents", "notes", "obsidian", "vault", "archive", "finance", "work_docs", "books"],
        "junction_required": False,
    },
    "03_Apps_Runtime": {
        "desc": "Portable apps, Python/Node/Rust runtimes, and CLI toolchains",
        "keywords": ["apps", "portable", "tools", "runtime", "venv", "conda", "miniconda", "anaconda", "nodejs", "node.js", "python", "sdk", "ide", "vscode"],
        "junction_required": True,
    },
    "04_Media_Entertainment": {
        "desc": "Games, movies, music, recordings, and creative media",
        "keywords": ["games", "steamlibrary", "epicgames", "movies", "videos", "music", "photos", "recordings"],
        "junction_required": False,
    },
    "05_Downloads_Inbox": {
        "desc": "Cross-app download staging areas and temporary dropboxes",
        "keywords": ["downloads", "download", "inbox", "baidunetdiskdownload", "quarkdownload", "temp", "tmp"],
        "junction_required": False,
    },
}


def load_taxonomy_config(config_path: Optional[str | Path] = None) -> Dict[str, Any]:
    """Load taxonomy rules from JSON (or YAML if PyYAML is installed), falling back to clean defaults."""
    candidate_paths: List[Path] = []
    if config_path:
        candidate_paths.append(Path(config_path))
    else:
        home = get_sdo_home()
        candidate_paths.extend([
            Path.cwd() / "taxonomy.json",
            Path.cwd() / "taxonomy.yaml",
            Path.cwd() / "taxonomy.yml",
            home / "taxonomy.json",
            home / "taxonomy.yaml",
        ])

    for path in candidate_paths:
        if not path.exists():
            continue
        raw = path.read_text(encoding="utf-8")
        if path.suffix.lower() in {".yaml", ".yml"}:
            try:
                import yaml  # type: ignore

                loaded = yaml.safe_load(raw)
            except ImportError as exc:
                raise RuntimeError(
                    f"Config {path} is YAML, but PyYAML is not installed. "
                    "Install with `pip install PyYAML` or use JSON format."
                ) from exc
        else:
            loaded = json.loads(raw)

        if not isinstance(loaded, dict) or "taxonomy" not in loaded:
            raise ValueError(f"Invalid taxonomy config in {path}: missing 'taxonomy' object.")

        return {
            "source": str(path),
            "protected_entities": {x.lower() for x in loaded.get("protected_entities", DEFAULT_PROTECTED_ENTITIES)},
            "active_download_extensions": {
                x.lower() for x in loaded.get("active_download_extensions", DEFAULT_ACTIVE_DOWNLOAD_EXTS)
            },
            "taxonomy": loaded["taxonomy"],
        }

    return {
        "source": "built-in defaults",
        "protected_entities": set(DEFAULT_PROTECTED_ENTITIES),
        "active_download_extensions": set(DEFAULT_ACTIVE_DOWNLOAD_EXTS),
        "taxonomy": DEFAULT_TAXONOMY,
    }


def get_whitelist_path() -> Path:
    return get_sdo_home() / "whitelist.json"


def load_whitelist() -> List[str]:
    path = get_whitelist_path()
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return [str(x) for x in data]
    except Exception:
        pass
    return []


def save_whitelist(entries: List[str]) -> None:
    deduped = sorted({os.path.normcase(os.path.abspath(e)) for e in entries})
    get_whitelist_path().write_text(json.dumps(deduped, indent=2, ensure_ascii=False), encoding="utf-8")


def add_to_whitelist(target: str) -> List[str]:
    current = load_whitelist()
    norm = os.path.normcase(os.path.abspath(target))
    if norm not in {os.path.normcase(os.path.abspath(x)) for x in current}:
        current.append(norm)
    save_whitelist(current)
    return load_whitelist()


def remove_from_whitelist(target: str) -> List[str]:
    norm = os.path.normcase(os.path.abspath(target))
    current = [x for x in load_whitelist() if os.path.normcase(os.path.abspath(x)) != norm]
    save_whitelist(current)
    return load_whitelist()


def is_whitelisted(path: str | Path, whitelist: Optional[List[str]] = None) -> bool:
    wl = whitelist if whitelist is not None else load_whitelist()
    if not wl:
        return False
    norm_p = os.path.normcase(os.path.abspath(str(path)))
    for item in wl:
        norm_w = os.path.normcase(os.path.abspath(item))
        if norm_p == norm_w or norm_p.startswith(norm_w + os.sep):
            return True
    return False
