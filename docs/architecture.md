# CLEARSPACE architecture

CLEARSPACE answers "what is on this machine, why does it matter, and what would happen if I acted?"
It answers in that order. v0.4 stops at "what would happen": there is no action module.

Principles:

1. **Local-first and offline.** No network calls exist in the application, not even telemetry.
2. **Read-only first.** No delete, move, rename or execute path; cleanup validates and previews only.
3. **Evidence before verdicts.** Recommendations carry the rule, measurements, confidence and risks.
4. **Honest gaps.** Unavailable checks say so. An empty result is never presented as proof of safety.
5. **Incremental by default.** Re-scans diff against the stored index instead of rebuilding summaries.
6. **Bounded work.** Candidate caps, timeouts, cancellation and file-count limits keep the UI responsive.

## Pipeline (implemented)

```
Discovery ─► Index ─► Analysis ─► Presentation
scanner      SQLite    rules       PySide6 pages
             tree      duplicates  (read-only)
                       apps
                       security
                       cleanup validation
```

There is no `Actions` stage in this version. The cleanup page runs the exact validator a future
action stage would use, then stops.

## Modules

| Package | Role | State |
|---|---|---|
| `core/scanner.py` | Iterative, symlink-safe walk; allocated size; exclusions; cancellation | done |
| `core/index.py` | Persistent tree, generation diffing, tombstones, subtree totals | done |
| `core/database.py` | SQLite WAL, additive migrations, batched writes | done |
| `core/drives.py`, `core/winfs.py` | Drive capacity, Windows allocated size and hard links | done |
| `core/duplicates.py` | Size → partial hash → full SHA-256, protection zones, report persistence | done |
| `core/apps.py` | OS app inventory, conservative folder attribution | done |
| `core/cleanup.py` | Re-validation and preview; refuses protected/reparse/changed items | done, read-only |
| `core/security.py` | Defender status and Authenticode through read-only PowerShell calls | Windows only |
| `core/startup.py`, `core/processes.py` | Startup/persistence inventory, process list with neutral indicators | done |
| `core/system_info.py` | Snapshot and cheap live metrics | done |
| `recommend/` | 15 directory rules + installer rule, protection veto, overlap merge, persistence | done |
| `evidence/models.py` | Finding/recommendation model | done |
| `ui/` | Sidebar shell, nine pages, theme, worker bridge | done |
| `analysis/`, `actions/`, `privacy/` | Isolated analyzers, reversible actions, opt-in network | **not built** |

## Threading and database ownership

SQLite connections are not shared across threads. The UI thread owns one connection for reads.
Every long task (scan, duplicate hashing, application inventory, cleanup validation, security
inventory) opens its own connection to the same database path and closes it when done. Results are
delivered through a `QObject` bridge in the UI thread; no widget is touched from a worker.

The scan controller lives in `ui/state.py`. Page timers exist only while their page is visible
(the System Monitor timer stops on `on_hide`).

## Incremental index

Identity is `(parent, name)`; renames appear as remove + add (NTFS file IDs are a later step).

- Unchanged (`size` + `mtime_ns`) entries cause no writes.
- New/changed entries stamp `changed_gen`.
- Removed entries are tombstoned with `deleted_gen`, never purged by a scan.
- Tombstones are only trusted for complete directory listings; unreadable directories and
  cancelled scans never mark anything removed.
- Hard-linked files are counted once (`counted`), but every name remains addressable.
- Symlinks, junctions and reparse points are never followed.

Subtree sizes for the drill-down use a recursive CTE over live nodes.

## Duplicate detection

1. Group live, counted files by exact size (SQL).
2. Hash first + last 64 KiB for groups with two or more members.
3. Full SHA-256 only for survivors, on a bounded thread pool (4 workers).
4. Protect `Windows` and `Program Files` by default; drop protected members before reporting.

Defaults: minimum 1 MiB, 250 000 candidates, cancellation checked per chunk. Persisted report
metadata distinguishes "checked, none found" from "never checked". Hard-linked names sharing the
same data are not counted as recoverable space.

## Application attribution

The inventory comes from the OS (Windows Uninstall registry keys, macOS `/Applications`). A data
folder is attributed only when a distinctive product token matches and no other app is an equally
plausible candidate. Generic vendor folders are never claimed on their own. Install locations
reported by the OS get the highest confidence. Associations are hints, never ownership proof.

## Security inventory

Read-only by construction:

- Defender state via `Get-MpComputerStatus`; no scan is started and no setting is changed.
- Authenticode via `Get-AuthenticodeSignature` for one selected file at a time, cached.
- Startup entries from Run/RunOnce keys, Startup folders and automatic services on Windows;
  LaunchAgents/Daemons on macOS; XDG autostart on Linux.
- Process list includes a neutral "runs from a user-writable folder" indicator. CPU/memory use is
  never treated as evidence of malware.

Scheduled tasks are not parsed: a wrong parser would misreport persistence, which is worse than
saying nothing. Non-Windows platforms report Defender/signature checks as unavailable.

## Cleanup validation (no action)

`core/cleanup.py` re-checks an item immediately before a future action would run:

- missing path, symlink/junction/reparse point → blocked;
- Windows/Program Files → blocked unless a rule explicitly permits that system zone;
- size/count drift beyond 5 % → marked changed and requires review;
- unreadable or over 400 000 files → marked, not silently accepted.

The UI preselects only `SAFE TO CLEAN` items, disables protected rows, and has no button that
deletes anything.

## Schema (migrations 1–5)

- Phase 1: `scans`, `directories`, `largest_files`, `category_stats`, `scan_errors`, `settings`.
- Index: `file_nodes`, `index_generations`.
- Recommendations: `recommendations`.
- Duplicates: `duplicate_groups`, `duplicate_members`, `duplicate_reports`.
- Settings are one JSON value (`app_settings`) with clamping and tolerant loading.

Migrations are append-only and applied in a transaction; an existing database upgrades in place.

## Windows notes

- `DirEntry.stat()` reports `nlink/ino` as 0, so hard-link detection needs an extra `os.stat()`
  for files ≥ 64 KiB. Smaller hard-linked files may be over-counted.
- Allocated size is cluster-rounded or queried with `GetCompressedFileSizeW` for compressed and
  sparse files. Tiny MFT-resident files are slightly over-estimated.
- Long paths use the extended prefix where needed.
- Defender/registry/service calls never request elevation.

## Deliberate limits

- No file content classification (images, video, documents) yet.
- No scheduled-task parsing.
- No file-ID rename tracking.
- No deletion, quarantine or undo; those require a separate reversible action layer and audit log.
- No network, accounts or cloud features.
