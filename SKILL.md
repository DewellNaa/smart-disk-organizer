---
name: smart-disk-organizer
description: Developer-first Windows disk architecture optimizer and PARA drive organizer. Diagnoses C: drive bloat (hiberfil/pagefile/WinSxS/CompactOS/VHDX/Chrome AI models), cleans dev caches (uv/npm/pip/Playwright/Edge), purges dormant project build artifacts (node_modules/.venv/target), compresses folders via NTFS LZX, hunts leftover installers and exact duplicates, relocates bloated AppData with NTFS Junction preservation, and organizes drives with atomic JSON rollback ledgers.
version: 2.3.3
license: MIT
---

# Smart Disk Organizer (`sdo`) Agent Skill

## Mandatory Safety Protocol
1. **Dry-Run First**: Always run read-only inspection or default dry-run commands with `--json` before executing destructive or move operations.
2. **Manifest Confirmation**: Present exact paths and sizes to the user before passing `--execute`.
3. **Recycle-Bin Only**: Deletions always route through Windows native Recycle Bin (`SHFileOperationW`); never invoke permanent `rmtree` or `del /f /s /q`.
4. **Built-in Guards**:
   - `clean`: Automatically detects running `uv`/`uvx` processes (e.g. MCP servers) and falls back to lock-safe archive cleanup instead of hanging.
   - `clean-dism`: Enforces a 12 GB WinSxS threshold before recommending `/ResetBase`.
   - `relocate`: Blocks directories containing live `.vhdx`/`.vmdk` virtual disks or nested `.pnpm` junction trees.

## Standard Workflows

### 1. C: Drive Emergency Triage
```bash
sdo diagnose --full --json
sdo clean --playwright --edge --json
sdo relocate --min-size-mb 300 --json
```

### 2. Reclaim Tens of GBs from Old Dev Projects
```bash
sdo purge D:\Workspaces --days 30 --min-size-mb 20 --json
# After user confirms:
sdo purge D:\Workspaces --days 30 --min-size-mb 20 --execute
```

### 3. Organize a Cluttered Drive with Zero Broken Paths
```bash
sdo analyze D: --config taxonomy.example.json --json
# After user confirms:
sdo organize D: --config taxonomy.example.json --execute
# Undo anytime:
sdo rollback <ledger_path>
```

### 4. Lossless NTFS Compression, VHDX Compaction & Duplicate Hunt
```bash
sdo compress D:\Archive --algo lzx --json
sdo compact-vhdx --json
sdo installers --min-size-mb 10 --json
sdo dedupe D:\Downloads --min-size-mb 10 --json
# Strictly read-only perceptual media similarity review (no --execute / delete flags)
sdo similar D:\Downloads --kind image --max-diff 5 --html --json
sdo similar D:\Videos --kind video --tolerance 10 --html --json
```
