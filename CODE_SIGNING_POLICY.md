# Code Signing Policy

Free code signing provided by [SignPath.io](https://signpath.io/), certificate by [SignPath Foundation](https://signpath.org/).

## Current Status (verify before trusting a download)

Signing is **conditional** on two repository configuration values being set:
`secrets.SIGNPATH_API_TOKEN` and `vars.SIGNPATH_ORGANIZATION_ID`.

- **Configured**: the release workflow submits both EXEs to SignPath and the packaging step fails hard if either binary is not `Valid` (Authenticode).
- **Not configured (default)**: binaries ship **unsigned**. The workflow logs an `UNSIGNED` warning but still publishes, so always check `Get-AuthenticodeSignature` before running a downloaded EXE. Unsigned builds will typically trigger a Windows SmartScreen warning on first launch.

Do not treat the mention of SignPath in documentation as a claim that a specific release is signed. Check the actual binary.

## Project Information
- **Project Name**: Smart Disk Organizer (`sdo`)
- **Repository**: https://github.com/DewellNaa/smart-disk-organizer
- **License**: MIT License (OSI-approved)
- **Privacy & Telemetry**: This software is 100% offline-first with zero telemetry, zero ads, and zero background services. The only optional network request is an explicit, user-triggered check against the GitHub Releases API (`GET /api/check-update`). See [PRIVACY.md](PRIVACY.md).

## Team Roles & Responsibilities
- **Authors / Committers**: Repository maintainers (`@DewellNaa`) and open-source contributors via Pull Requests.
- **Reviewers & Approvers**: Repository owner (`@DewellNaa`), responsible for reviewing all commits, verifying automated test gates (`pytest`), and approving SignPath signing requests for tagged releases.

## Build Provenance & Signing Scope
1. **Trusted Build System**: All release binaries are built exclusively on public GitHub-hosted Windows runners via [`.github/workflows/release.yml`](.github/workflows/release.yml) from immutable tagged commits (`v*`).
2. **Signed Artifacts**: Only the project's own compiled executables (`SmartDiskOrganizer.exe` in both `--onedir` and `--onefile` builds) are submitted for signing. Third-party runtimes and upstream libraries are not altered or re-signed under our identity.
3. **Key Security**: Project maintainers never have access to private signing keys. All signing operations are executed inside SignPath's isolated infrastructure and require explicit approval for production releases.
4. **Incident Response**: If a repository credential or build workflow is ever suspected of compromise, maintainers will immediately revoke GitHub tokens/secrets, notify SignPath Foundation to revoke affected certificates if necessary, and publish a GitHub Security Advisory.
