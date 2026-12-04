# Roadmap

Status as of v0.4.0. "Done" means implemented and covered by automated tests on the development
platform (macOS); Windows-specific code paths still need a verification pass on real Windows.

| Stage | State |
|---|---|
| 0. Phase 1 read-only MVP | Done |
| 1a. Windows hardening + incremental file index | Done |
| 1b. Index wired into UI | Done; file-ID rename tracking still TODO |
| 2. Evidence model, recommender, directory rules | Done (15 rules + installer rule) |
| 3. Duplicates (size → partial hash → SHA-256, hard-link aware) | Done |
| 4. Application inventory and conservative attribution | Done for Windows + macOS; Linux TODO |
| 5. Cleanup | **Preview and validation only.** No delete/quarantine/undo yet |
| 6. Content analyzers (images, video, documents, archives) | Not started |
| 6b. Dashboard, thumbnails, Organizer plan box | Dashboard done; thumbnails/organizer not started |
| 7. Security subsystem | Defender, signatures, startup, processes, monitor done; integrity/investigation views partial |
| 8. Packaging and polish | PyInstaller/MSIX, code signing, installer — not started |

## Next, in order

1. **Windows verification pass.** Run the suite and the app on Windows 11; exercise Defender,
   Authenticode, registry and service inventory; fix platform-specific defects.
2. **File-ID tracking.** Use NTFS file IDs to treat renames as renames instead of remove + add.
3. **Scheduled tasks.** Parse Task Scheduler through a structured interface, not localised text.
4. **Reversible action layer.** Quarantine/Recycle Bin, per-item audit log, dry-run, undo. It must
   call the existing cleanup validator immediately before every action and default to off.
5. **Hash cache.** Persist content hashes keyed by size + mtime so duplicate checks get cheaper.
6. **Packaging.** Signed installer, first-run privacy notice, crash-free uninstall that preserves
   the user's database unless explicitly removed.

## Explicit non-goals for v0.4

- Automatic deletion or "one-click clean".
- Registry cleaning.
- Antivirus behaviour or malware verdicts.
- Cloud sync, accounts or telemetry.
- Network access of any kind.
