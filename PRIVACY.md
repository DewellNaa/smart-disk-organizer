# Privacy & Safety Policy

Smart Disk Organizer (`sdo`) is designed with strict local-first privacy and data safety guarantees:

- **Zero Telemetry & Zero Analytics**: No usage statistics, file paths, disk names, or crash dumps are ever collected or transmitted.
- **Offline by Default**: The desktop GUI binds strictly to `127.0.0.1` (loopback only) and exits cleanly when the window is closed.
- **Opt-In Update Check**: Network access occurs *only* when the user explicitly clicks **Updates / 检查更新**, which performs a single read-only HTTPS GET request to the public GitHub Releases API.
- **Reversible Cleanup**: Cleanup actions preview affected files first and route deletions through the native Windows Recycle Bin (`SHFileOperationW` with `FOF_ALLOWUNDO`) rather than irreversible deletion, with JSON rollback ledgers for directory moves.
