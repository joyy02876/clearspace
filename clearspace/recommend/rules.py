"""Transparent, data-driven rules. Each rule says what it matched, why that usually means
the data is regenerable/disposable, and what could go wrong. No machine learning (yet).

Paths are matched in normalised form: lowercase with forward slashes.
Rules are checked in order; the first match wins.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from ..evidence.models import Classification as C

SAFE, REVIEW = C.SAFE, C.REVIEW

# Hard "never recommend" zones (drive-anchored). Items inside become PROTECTED unless a rule
# explicitly allows the system zone (e.g. Windows\Temp).
DEFAULT_SYSTEM_ZONES = (r"^[a-z]:/windows(/|$)", r"^[a-z]:/program files( \(x86\))?(/|$)")


def norm(path: str) -> str:
    return path.replace("\\", "/").lower().rstrip("/")


@dataclass(frozen=True)
class DirRule:
    id: str
    names: frozenset[str]            # lowercase directory names that trigger a check
    pattern: re.Pattern[str]         # matched against the normalised full path
    classification: C
    confidence: float
    title: str
    explanation: str
    risks: str
    action: str
    sibling_any: tuple[str, ...] = ()   # one of these must sit next to the folder (lowercase)
    child_any: tuple[str, ...] = ()     # one of these must exist inside the folder (lowercase)
    allows_system_zone: bool = False


def _r(id_: str, names: str, pattern: str, cls: C, conf: float, title: str, why: str, risks: str,
       action: str, **kw) -> DirRule:
    return DirRule(id_, frozenset(names.split("|")), re.compile(pattern), cls, conf, title, why,
                   risks, action, **kw)


_BROWSER = r"/appdata/local/(google/chrome|microsoft/edge|bravesoftware/brave-browser|vivaldi)/user data/[^/]+"

DIR_RULES: tuple[DirRule, ...] = (
    _r("user_temp", "temp", r"/appdata/local/temp$", SAFE, 0.80, "User temporary files",
       "This is the per-user Windows temp folder; applications create files here that are expected to be disposable.",
       "Files in use by running programs cannot be removed; a few programs keep working files here between sessions.",
       "Close open programs, then clean with Windows Storage Settings or CLEARSPACE's cleanup (later version)."),
    _r("windows_temp", "temp", r"/windows/temp$", REVIEW, 0.60, "Windows temporary files",
       "System-wide temp folder used by installers and services.",
       "Needs administrator rights and files may belong to running installers or services.",
       "Prefer Windows Storage Settings > Temporary files.", allows_system_zone=True),
    _r("win_update_cache", "download", r"/windows/softwaredistribution/download$", REVIEW, 0.60,
       "Windows Update download cache",
       "Holds downloaded update packages that Windows can fetch again.",
       "Removing during an update can corrupt that update; needs administrator rights.",
       "Use Windows Storage Settings or Disk Cleanup (Windows Update Cleanup).", allows_system_zone=True),
    _r("inet_cache", "inetcache", r"/appdata/local/microsoft/windows/inetcache$", SAFE, 0.85,
       "Internet cache", "Cached web content for Windows components; it is rebuilt on demand.",
       "Pages may load slightly slower once.", "Clean via Settings or CLEARSPACE cleanup (later version)."),
    _r("browser_cache", "cache|code cache|gpucache", _BROWSER + r"/(cache|code cache|gpucache)$", SAFE, 0.90,
       "Browser cache",
       "Chromium-based browsers store re-downloadable web content here; it is rebuilt automatically.",
       "The browser must be closed (locked files are skipped); sites load slower once. Login data is not stored here.",
       "Clear it from the browser's own settings (Clear browsing data > Cached images and files)."),
    _r("firefox_cache", "cache2", r"/appdata/local/mozilla/firefox/profiles/[^/]+/cache2$", SAFE, 0.90,
       "Firefox cache", "Re-downloadable web content cached by Firefox.",
       "Firefox must be closed; pages load slower once.", "Clear it from Firefox settings (Cookies and Site Data > Clear)."),
    _r("shader_cache", "d3dscache|dxcache|glcache", r"/appdata/local/(d3dscache|nvidia/(dxcache|glcache))$",
       SAFE, 0.85, "GPU shader cache", "Compiled shaders that games and apps regenerate automatically.",
       "The first launch of games may stutter while shaders rebuild.", "Clear via Windows Storage Settings or the GPU driver panel."),
    _r("crash_dumps", "crashdumps", r"/appdata/local/crashdumps$", REVIEW, 0.60, "Application crash dumps",
       "Memory dumps written when programs crash.",
       "You may want them if you are debugging a crash or reporting a bug.", "Review the dump dates, then remove old ones."),
    _r("pip_cache", "cache", r"/appdata/local/pip/cache$", SAFE, 0.85, "pip download cache",
       "Downloaded Python packages that pip fetches again when needed.", "Reinstalls need to re-download packages.",
       "Run `pip cache purge`."),
    _r("npm_cache", "npm-cache", r"/npm-cache$", SAFE, 0.85, "npm download cache",
       "Downloaded npm packages that npm fetches again when needed.", "Offline installs will fail until re-downloaded.",
       "Run `npm cache clean --force`."),
    _r("gradle_cache", "caches", r"/\.gradle/caches$", REVIEW, 0.70, "Gradle dependency cache",
       "Downloaded build dependencies that Gradle can fetch again.",
       "The next build is slow and needs network access.", "Run `gradle --stop`, then remove selectively."),
    _r("pycache", "__pycache__", r"/__pycache__$", SAFE, 0.90, "Python bytecode cache",
       "Compiled Python files that Python regenerates automatically.", "None beyond a slightly slower first import.",
       "Safe to delete; Python recreates it."),
    _r("node_modules", "node_modules", r"/node_modules$", REVIEW, 0.75, "Node.js dependencies",
       "Packages installed from package.json; `npm install` recreates them.",
       "Needs network access to rebuild; patched or locally linked packages would be lost.",
       "Delete only for projects you are not working on, then run `npm install` when needed.",
       sibling_any=("package.json",)),
    _r("python_venv", ".venv|venv", r"/(\.venv|venv)$", REVIEW, 0.70, "Python virtual environment",
       "A virtual environment holds installed packages and can usually be recreated from the project's requirements.",
       "Any package versions not recorded in requirements would be lost.",
       "Confirm the project has requirements.txt or pyproject.toml, then recreate it when needed.",
       child_any=("pyvenv.cfg",)),
    _r("rust_target", "target", r"/target$", REVIEW, 0.65, "Rust build output",
       "Compiled artifacts from `cargo build`; they are regenerated by building.",
       "Rebuilding can take a long time.", "Run `cargo clean` in the project.", sibling_any=("cargo.toml",)),
)

RULE_NAMES: frozenset[str] = frozenset(n for r in DIR_RULES for n in r.names)
INSTALLER_EXTS = ("exe", "msi")
INSTALLER_MIN_BYTES = 1024 * 1024
INSTALLER_MIN_AGE_DAYS = 90
