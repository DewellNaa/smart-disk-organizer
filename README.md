# Smart Disk Organizer (`sdo`) v2.3.3

<div align="center">

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](https://opensource.org/licenses/MIT)
[![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6.svg?logo=windows)](https://www.microsoft.com)
[![Python](https://img.shields.io/badge/Python-3.8%2B%20(Zero%20Deps)-3776AB.svg?logo=python)](https://www.python.org)
[![Safety](https://img.shields.io/badge/Safety-Recycle%20Bin%20%2B%20NTFS%20Junction%20%2B%20Rollback-brightgreen.svg)](#core-safety-guarantees)
[![Agent-Native](https://img.shields.io/badge/Agent--Native-llms.txt%20%2B%20SKILL.md-purple.svg)](#ai-agent-integration)

**The all-in-one, developer-first Windows disk cleaner, space optimizer, and PARA drive organizer.**  
*Zero third-party dependencies. Native NTFS Junction preservation. Recycle-Bin-only safety. Atomic JSON rollback.*

**English** · [简体中文](README_CN.md) · [llms.txt](llms.txt) · [SKILL.md](SKILL.md)

</div>

---

## Why Smart Disk Organizer v2.0?

Developers and power users on Windows face two painful storage problems at once:
1. **C: drive constantly turns red** from silent bloat (`uv`/`npm`/`pip` caches, outdated Playwright/Edge binaries, Electron `*-updater` leftovers, `AppData` giants, `WinSxS`, and Chrome's ~4 GB on-device AI model).
2. **Secondary drives (`D:\`) turn into a flat swamp** of 100+ mixed project folders, dormant `node_modules`/`.venv`/`target` trees, leftover installers, and duplicate archives — and naive file organizers break your `PATH`, IDEs, and scripts.

**Smart Disk Organizer (`sdo`) v2.0** unifies system-level disk architecture optimization and PARA drive organization into a single zero-dependency CLI:

- **NTFS Junction Preservation (`organize` & `relocate`)**: Move dev workspaces, runtimes, or bloated `AppData` folders to clean PARA buckets or another drive while leaving transparent NTFS Junctions behind — **zero broken scripts, zero broken IDEs**.
- **Dormant Build Artifact Sweeper (`purge`)**: Inspired by `kondo` & `npkill` — finds inactive `node_modules`, `.venv`, `target`, `.next`, `dist`, and `__pycache__` older than N days and recycles them safely.
- **NTFS Transparent Compression (`compress`)**: Inspired by `CompactGUI` — manages Windows `CompactOS` and folder-level `LZX` / `XPRESS16K` compression while automatically evaluating already-compressed media/archives.
- **3-Stage Zero-False-Positive Deduplicator (`dedupe`)**: Inspired by `Czkawka` — buckets by exact size, pre-filters with 4 KB head+tail hashes, and confirms with full `BLAKE2b`.
- **Leftover Installer Hunter (`installers`) & Large-File Radar (`radar`)**: Instantly spot forgotten `.exe`/`.msi`/`.iso` installers and top space hogs (skipping OneDrive cloud placeholders so nothing gets accidentally downloaded).
- **Battle-Tested Dev & System Guards**:
  - Auto-detects active `uv`/`uvx` processes (e.g. MCP servers) to avoid cache-lock hangs.
  - Enforces a 12 GB `WinSxS` heuristic before running `DISM /ResetBase`.
  - Detects Chrome's hidden ~4 GB `OptGuideOnDeviceModel` and prints the exact Group Policy fix.
  - Hard-blocks moving/deleting directories containing `.vhdx`/`.vmdk` virtual disks or nested `.pnpm` junction trees.
- **Agent-Native (`--json`, `llms.txt`, `SKILL.md`)**: Every command supports `--json` and defaults to safe dry-run previews, ready for Claude Code, Cursor, Codex, and Antigravity.

---

## Installation

### From Source (Zero External Dependencies)
```bash
git clone https://github.com/DewellNaa/smart-disk-organizer.git
cd smart-disk-organizer
pip install -e .
```

Or run directly without installing:
```bash
python disk_organizer.py --help
```

---

## Quick Start

```bash
# Interactive menu (no arguments)
sdo

# 1. Full system storage & architecture diagnosis (drives, hiberfil/pagefile, CompactOS, WinSxS, VHDX, Chrome AI)
sdo diagnose --full

# 2. Preview developer & AI cache cleanup (dry-run by default; add --execute to apply)
sdo clean --playwright --edge
sdo clean --execute

# 3. Sweep dormant project build artifacts (>30 days inactive)
sdo purge D:\Workspaces --days 30 --min-size-mb 20
sdo purge D:\Workspaces --days 30 --min-size-mb 20 --execute

# 4. Organize a cluttered drive using customizable PARA + Johnny.Decimal rules
sdo analyze D: --config taxonomy.example.json
sdo organize D: --config taxonomy.example.json --execute

# 5. Undo any organize/relocate session atomically
sdo rollback ~/.smart-disk-organizer/ledgers/organize_ledger_YYYYMMDD_HHMMSS.json

# 6. Scan bloated AppData & relocate seamlessly across drives with NTFS Junction
sdo relocate --min-size-mb 300
sdo relocate "C:\Users\You\AppData\Roaming\LargeApp" --execute

# 7. Analyze & apply lossless NTFS transparent compression (LZX)
sdo compress D:\OldProjects --algo lzx
sdo compress D:\OldProjects --algo lzx --execute

# 8. Multi-threaded interactive HTML5 Treemap (WizTree-style, offline, click to zoom + copy sdo commands)
sdo treemap D:\Workspaces --open

# 9. Hunt leftover installers, large files, and exact duplicates
sdo installers --min-size-mb 10
sdo radar --drives C,D --min-size-mb 500
sdo dedupe D:\Downloads --min-size-mb 10

# Read-only perceptual similar image/video finder (Czkawka-backed, never deletes, offline side-by-side HTML preview)
sdo similar D:\Downloads --open
sdo similar D:\Videos --kind video --tolerance 10 --open

# 9. Discover & compact WSL2 / Docker VHDX virtual disks (dry-run by default)
sdo compact-vhdx
sdo compact-vhdx "C:\Users\You\AppData\Local\Docker\wsl\disk\docker_data.vhdx" --execute

# 10. Optional local AI fallback (Ollama / OpenAI-compatible, metadata-only)
sdo analyze D: --ai --ai-model gemma3:4b

# 11. Protect critical paths & inspect audit history
sdo whitelist add D:\CriticalVault
sdo history --json
```

---

## Customizing Taxonomy Rules

Copy `taxonomy.example.json` to `taxonomy.json` (in your current directory or `~/.smart-disk-organizer/taxonomy.json`) and tailor the keywords to your own folders. YAML (`taxonomy.yaml`) is also supported when `PyYAML` is installed.

- **Collision-safe**: Conflicting filenames automatically get `_1`, `_2` suffixes instead of overwriting.
- **Active-download guard**: Files ending in `.crdownload`, `.part`, `.partial`, `.tmp`, `.aria2` are automatically skipped.

---

## AI Agent Integration

Point your AI coding agent directly at `llms.txt`:
> Install and use Smart Disk Organizer by reading `https://raw.githubusercontent.com/DewellNaa/smart-disk-organizer/main/llms.txt`

Or drop `SKILL.md` into your agent's skills directory. All commands expose clean `--json` output and safe dry-run defaults.

---

## Core Safety Guarantees

1. **Dry-Run by Default**: `clean`, `purge`, `organize`, `relocate`, `compress`, and `installers` never modify disk state unless `--execute` is explicitly passed.
2. **Native Recycle Bin Only**: Deletions route through Win32 `SHFileOperationW` (`FOF_ALLOWUNDO`), never permanent `rm -rf`.
3. **Atomic Reconciliation & Audit History**: Every execution logs before/after free space and rollback ledgers in `~/.smart-disk-organizer/`.

## Desktop GUI (`v2.3.3`)

Launch the standalone dark-first interactive Sunburst desktop GUI (`sdo gui`) or download a portable build from [GitHub Releases](https://github.com/DewellNaa/smart-disk-organizer/releases):

- **`SmartDiskOrganizer-v2.3.3-win64.zip`** (~9 MB): light build. Auto-detects locally installed Everything / Czkawka; falls back to built-in scanners.
- **`SmartDiskOrganizer-v2.3.3-turbo-win64.zip`** (~27 MB): turbo build. Bundles **Czkawka CLI (Rust, MIT)** for out-of-the-box multi-threaded duplicate scanning; Everything MFT acceleration (`es.exe`) is auto-detected when Everything Desktop is installed and running (falling back to built-in parallel `os.scandir` otherwise).

Run `sdo engines` to see which engines are active. Functionality is identical; only scan speed differs.

![Smart Disk Organizer Sunburst GUI](assets/preview-sunburst.png)

## Code Signing & Privacy

The release pipeline is wired for free code signing via [SignPath.io](https://signpath.io/), certificate by [SignPath Foundation](https://signpath.org/). Signing activates automatically **only when the repository owner configures the SignPath secrets/variables**. Until then, released binaries are **unsigned** — verify the `SignerCertificate` field before trusting them, and expect a SmartScreen warning on first run. See [CODE_SIGNING_POLICY.md](CODE_SIGNING_POLICY.md) for the exact current status, build provenance, and signing scope. [PRIVACY.md](PRIVACY.md) documents zero-telemetry guarantees.

## License

MIT License — see [LICENSE](LICENSE).
