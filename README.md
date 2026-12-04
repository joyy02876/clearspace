# CLEARSPACE

Local-first storage intelligence for Windows, built in Python, PySide6 and SQLite. CLEARSPACE
maps what occupies a drive, explains what might be recoverable, finds duplicate content, checks
installed applications and gives a read-only security inventory. It is designed to be useful
before it is allowed to change anything.

**v0.4 is read-only.** There is no delete, move, rename or execute path anywhere in the
application. Cleanup recommendations can be re-validated and previewed; acting on them is a
later, separately reviewed stage.

## What it does

| Page | Purpose |
|---|---|
| Dashboard | Drive capacity, latest index, recoverable estimate, duplicates, recent scans, category breakdown |
| Storage Analyzer | Drill-down with a treemap, folder/file tables, file types, largest files under the current folder |
| Applications | Installed programs, install locations, conservative attribution of AppData folders |
| Duplicate Finder | Size grouping → partial SHA-256 → full SHA-256, hard-link aware, protected zones skipped |
| Cleanup Center | Rule-based recommendations with evidence, validation, explicit selection; **preview only** |
| Security Center | Defender status, startup entries, running processes, on-demand signature checks (Windows-only parts say so) |
| System Monitor | Live CPU/memory/disk/network, volumes, top processes; timer stops when the page is hidden |
| History | Every scan, diagnostics, unreadable locations, index metadata maintenance |
| Settings | Theme, scan exclusions, duplicate minimum size, local database tools |

Everything is computed from local data. The app makes no network calls.

## Safety model

- **Read-only:** no code path deletes, moves or executes user files. Recommendation cards are
  estimates, not verdicts; every one carries its rule, evidence and risks.
- **Protected zones:** Windows and Program Files are never recommended for cleanup, and cleanup
  validation refuses reparse points, protected zones and paths that changed since the scan.
- **No elevation:** the app never asks for administrator rights.
- **Local hashes:** duplicate detection hashes files locally, never uploads them.
- **Honest gaps:** Windows-only checks report "unavailable" on other platforms instead of
  guessing. A completed scan with zero recommendations does not claim the disk is clean.

## Platform support

| Capability | Windows 10/11 | macOS (development) | Linux |
|---|---|---|---|
| Scan, index, recommendations | yes | yes | yes |
| Duplicates / applications | yes | duplicates yes; apps from `/Applications` | duplicates yes; app inventory not implemented |
| Startup inventory | Run keys, Startup folders, automatic services | LaunchAgents/Daemons | XDG autostart |
| System monitor / processes | yes | yes | yes |
| Defender status, Authenticode | yes | unavailable | unavailable |

The primary target is Windows. Development and automated tests also run on macOS; Windows-only
paths are covered by unit tests with mocks and must still be exercised on a real Windows machine.

## Install and run

Windows:
```
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

macOS/Linux:
```
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
python main.py
```

Dependencies: PySide6 ≥ 6.7 and psutil ≥ 5.9. Python 3.12 is required by `pyproject.toml`.

### Run against a safe demo

The demo generator writes only inside `demo/`, creates synthetic files, indexes them into
`demo/demo.db`, and prints the command to launch the UI against that database:

```
python tools/make_demo.py
CLEARSPACE_DB="$PWD/demo/demo.db" python main.py
```

PowerShell:
```
python tools/make_demo.py
$env:CLEARSPACE_DB="$PWD\demo\demo.db"; python main.py
```

`CLEARSPACE_DATA_DIR` overrides the whole data directory; `CLEARSPACE_DB` overrides the database
file only. Neither is required for normal use.

## Tests and tools

```
pip install -r requirements-dev.txt
python -m pytest
python tools/benchmark.py 10000 100000   # synthetic scan benchmark
python tools/recommend_demo.py <folder>  # throwaway DB, prints rule output
python tools/ui_smoke.py --db demo/demo.db --out artifacts/screenshots
python tools/ui_flow.py                  # end-to-end desktop demo flow
```

`ui_smoke.py` renders every page offscreen with Qt and saves screenshots. `ui_flow.py` drives the
real widgets through the whole demo — navigation, scans, cancellation, duplicate search, cleanup
validation, security tabs, monitor controls and settings — and fails on any broken button. Both
run headless; neither is a substitute for using the app. The test suite uses synthetic trees only.

## Deployment

CLEARSPACE is a native PySide6 desktop application. **There is no browser, WebAssembly or hosted
build, and no simulator.** Each GitHub release carries two desktop artifacts:

- `CLEARSPACE-<tag>-windows.zip` — Windows x64 executable
- `CLEARSPACE-<tag>-macos-arm64.zip` — macOS Apple Silicon app bundle

- **CI** (`.github/workflows/ci.yml`) runs the test suite on Ubuntu and Windows, then on Windows
  builds the demo database, renders every page and runs the full desktop flow.
- **Release** (`.github/workflows/release.yml`) runs on a `v*` tag. It tests and builds both
  platforms, runs the full desktop flow on macOS, signs the app bundle ad hoc, and publishes both
  archives only after both builds pass.

To publish a new version, bump the version, commit, then push a tag:

```
git tag v0.4.1
git push origin v0.4.1
```

On macOS, unzip the archive, move `CLEARSPACE.app` to Applications, and right-click → Open the
first time. The app is ad-hoc signed but not notarized because no Apple Developer certificate is
used, so Gatekeeper may ask for confirmation. Only the arm64 (Apple Silicon) bundle is published.

Windows-only integrations (Defender status, Authenticode signatures) are claimed only where they
run and are exercised by Windows CI. Build locally on either platform:

```
pip install -r requirements.txt pyinstaller
# Windows
pyinstaller --noconfirm --clean --windowed --name CLEARSPACE main.py
# macOS
pyinstaller --noconfirm --clean --windowed --name CLEARSPACE \
  --osx-bundle-identifier com.joyy02876.clearspace main.py
```

## Data and privacy

- The database lives in `%LOCALAPPDATA%\CLEARSPACE\clearspace.db` on Windows and
  `~/.local/share/CLEARSPACE/clearspace.db` elsewhere.
- History → "Forget index data…" removes CLEARSPACE's index, recommendations and duplicate
  metadata for one root. It never touches files.
- SQLite runs in WAL mode with additive, versioned migrations. Existing databases from v0.3 are
  upgraded in place.
- Recommendations are advisory and may be wrong. Confidence is a fixed rule trust level, not a
  probability.

## Documentation

- [docs/architecture.md](docs/architecture.md) — pipeline, modules, schema, indexing invariants
- [docs/development_roadmap.md](docs/development_roadmap.md) — what is done, what is deliberately
  not built yet
