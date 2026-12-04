"""Installed applications and conservative storage attribution.

Inventory sources
- Windows: registry Uninstall keys (HKLM 64/32-bit + HKCU), the same source Windows Settings
  uses. Updates and system components are skipped.
- macOS: /Applications and ~/Applications bundles (development/testing convenience).
- Linux: not implemented yet.

Attribution rules
- A folder is only associated with an app when a distinctive name token matches AND no other
  app is an equally good candidate. Generic vendor folders ("Microsoft", "Google", ...) are
  never claimed on their own; the specific product subfolder must match.
- Install locations reported by the OS get the highest confidence.
- These are associations, not proof of ownership. Nothing is ever deleted automatically.
"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field

from .index import FileIndex

_REGISTRY_ROOTS = (
    ("HKLM", r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    ("HKLM", r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
    ("HKCU", r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
)
_UPDATE_TYPES = {"security update", "update rollup", "hotfix", "service pack"}
_GENERIC = {
    "microsoft", "google", "apple", "inc", "ltd", "llc", "corp", "corporation", "company",
    "app", "apps", "application", "software", "windows", "program", "programs", "update",
    "updater", "setup", "installer", "version", "client", "desktop", "home", "pro", "plus",
    "free", "trial", "beta", "64", "32", "x64", "x86", "the", "and", "for", "with", "packages",
    "local", "roaming", "programdata", "data", "cache", "temp",
}


@dataclass(frozen=True)
class InstalledApp:
    name: str
    publisher: str = ""
    version: str = ""
    install_location: str = ""
    estimated_size_bytes: int | None = None
    source: str = ""

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.name.lower(), self.version.lower(), self.install_location.lower())


@dataclass
class AppAssociation:
    path: str
    size_bytes: int
    file_count: int
    confidence: float
    reason: str
    kind: str = "data"          # "install" | "data"


@dataclass
class AppStorage:
    app: InstalledApp
    associations: list[AppAssociation] = field(default_factory=list)

    @property
    def data_bytes(self) -> int:
        return sum(a.size_bytes for a in self.associations)

    @property
    def files(self) -> int:
        return sum(a.file_count for a in self.associations)

    @property
    def confidence(self) -> float:
        return max((a.confidence for a in self.associations), default=0.0)


def _text(value: object) -> str:
    return str(value).strip() if value is not None else ""


def app_from_values(values: dict[str, object], source: str = "registry") -> InstalledApp | None:
    """Build an app from one normalized registry key, or None if it should be skipped."""
    low = {str(k).lower(): v for k, v in values.items()}
    if str(low.get("systemcomponent", "0")) == "1":
        return None
    if low.get("parentkeyname"):
        return None
    if _text(low.get("releasetype")).lower() in _UPDATE_TYPES:
        return None
    name = _text(low.get("displayname"))
    if not name:
        return None
    size = None
    raw_size = low.get("estimatedsize")
    try:
        if raw_size is not None and int(raw_size) > 0:
            size = int(raw_size) * 1024
    except (TypeError, ValueError):
        size = None
    return InstalledApp(
        name=name,
        publisher=_text(low.get("publisher")),
        version=_text(low.get("displayversion")),
        install_location=_text(low.get("installlocation")),
        estimated_size_bytes=size,
        source=source,
    )


def _windows_apps() -> list[InstalledApp]:
    import winreg  # type: ignore[import-not-found]

    out: list[InstalledApp] = []
    hives = {"HKLM": winreg.HKEY_LOCAL_MACHINE, "HKCU": winreg.HKEY_CURRENT_USER}
    flags = getattr(winreg, "KEY_WOW64_64KEY", 0) | winreg.KEY_READ
    for hive_name, path in _REGISTRY_ROOTS:
        try:
            root = winreg.OpenKey(hives[hive_name], path, 0, flags)
        except OSError:
            continue
        with root:
            i = 0
            while True:
                try:
                    sub_name = winreg.EnumKey(root, i)
                except OSError:
                    break
                i += 1
                try:
                    with winreg.OpenKey(root, sub_name, 0, flags) as sub:
                        values: dict[str, object] = {}
                        j = 0
                        while True:
                            try:
                                key, val, _ = winreg.EnumValue(sub, j)
                            except OSError:
                                break
                            j += 1
                            values[key] = val
                except OSError:
                    continue
                app = app_from_values(values, source=hive_name)
                if app:
                    out.append(app)
    return out


def _mac_apps() -> list[InstalledApp]:
    import plistlib
    from pathlib import Path

    out: list[InstalledApp] = []
    for base in (Path("/Applications"), Path.home() / "Applications"):
        if not base.is_dir():
            continue
        for bundle in sorted(base.glob("*.app")):
            info = bundle / "Contents" / "Info.plist"
            name = bundle.stem
            version = publisher = ""
            try:
                with info.open("rb") as fh:
                    data = plistlib.load(fh)
                name = str(data.get("CFBundleDisplayName") or data.get("CFBundleName") or name)
                version = str(data.get("CFBundleShortVersionString") or "")
                publisher = str(data.get("CFBundleIdentifier") or "")
            except (OSError, ValueError):
                pass
            out.append(InstalledApp(name, publisher, version, str(bundle),
                                    None, "Applications"))
    return out


def installed_apps() -> list[InstalledApp]:
    if sys.platform == "win32":
        apps: list[InstalledApp] = []
        try:
            apps = _windows_apps()
        except Exception:
            apps = []
    elif sys.platform == "darwin":
        apps = _mac_apps()
    else:
        apps = []
    seen: set[tuple[str, str, str]] = set()
    unique: list[InstalledApp] = []
    for app in sorted(apps, key=lambda a: a.name.lower()):
        if app.key in seen:
            continue
        seen.add(app.key)
        unique.append(app)
    return unique


def tokens(text: str) -> set[str]:
    parts = re.split(r"[^a-z0-9]+", text.lower())
    return {p for p in parts if len(p) >= 2 and p not in _GENERIC}


def association_score(app_name: str, publisher: str, candidate: str) -> float:
    """0 when nothing distinctive matches. 0.85 for an exact product-folder match."""
    app_tokens = tokens(app_name)
    pub_tokens = tokens(publisher)
    cand_tokens = tokens(candidate)
    if not app_tokens or not cand_tokens:
        return 0.0
    shared = app_tokens & cand_tokens
    if not shared:
        return 0.0
    if len(cand_tokens) == 1 and cand_tokens <= app_tokens and len(cand_tokens) == len(shared):
        return 0.85 if len(cand_tokens) == len(app_tokens) else 0.72
    score = 0.62 + 0.05 * (len(shared) - 1)
    if pub_tokens & cand_tokens:
        score += 0.05
    return min(0.88, score)


def _candidate_folders(idx: FileIndex, root_id: int) -> list[tuple[int, str, int, int, str]]:
    """(id, path, bytes, files, display_name) for app-data style folders, vendor and product level."""
    candidates: list[tuple[int, str, int, int, str]] = []
    memo: dict = {}
    bases: list[int] = []
    for dir_id, _parent, _name in idx.find_dirs(
            root_id, {"local", "roaming", "locallow", "programdata"}):
        path = idx.node_path(dir_id, memo).replace("\\", "/").lower()
        if (path.endswith("/appdata/local") or path.endswith("/appdata/roaming")
                or path.endswith("/appdata/locallow") or path.endswith("/programdata")):
            bases.append(dir_id)
    for base_id in bases:
        for child_id, name, is_dir, size, files in idx.children_totals(base_id, limit=400):
            if not is_dir or size <= 0:
                continue
            child_path = idx.node_path(child_id, memo)
            candidates.append((child_id, child_path, size, files, name))
            if len(candidates) >= 500:
                return candidates
    seen_paths = {c[1].lower() for c in candidates}
    for child_id, child_path, size, files, name in list(candidates):
        if size <= 0:
            continue
        for sub_id, sub_name, sub_dir, sub_size, sub_files in idx.children_totals(child_id, limit=40):
            if not sub_dir or sub_size <= 0 or sub_path_seen(seen_paths, idx, sub_id, memo):
                continue
            sub_path = idx.node_path(sub_id, memo)
            candidates.append((sub_id, sub_path, sub_size, sub_files, f"{name} / {sub_name}"))
            seen_paths.add(sub_path.lower())
            if len(candidates) >= 900:
                return candidates
    return candidates


def sub_path_seen(seen_paths: set[str], idx: FileIndex, node_id: int, memo: dict) -> bool:
    return idx.node_path(node_id, memo).lower() in seen_paths


def associate_apps(db, root: str, apps: list[InstalledApp]) -> list[AppStorage]:
    """Attach indexed storage to apps without guessing: ambiguous folders are left unclaimed."""
    idx = FileIndex(db)
    root_id = idx.root_id(root)
    if root_id is None:
        return [AppStorage(a) for a in apps]
    candidates = _candidate_folders(idx, root_id)
    scores: list[tuple[float, int, int]] = []   # (score, app_index, candidate_index)
    for ai, app in enumerate(apps):
        for ci, (_nid, _path, _size, _files, display) in enumerate(candidates):
            s = association_score(app.name, app.publisher, display)
            if s >= 0.60:
                scores.append((s, ai, ci))
    scores.sort(key=lambda x: (-x[0], x[1], x[2]))

    claimed: dict[int, tuple[int, float]] = {}   # candidate -> (app_index, score)
    for score, ai, ci in scores:
        if ci in claimed:
            continue
        rivals = [s for s, a2, c2 in scores if c2 == ci and a2 != ai and abs(s - score) < 0.04]
        if rivals:  # two apps are equally plausible: stay silent
            continue
        claimed[ci] = (ai, score)

    out = {i: AppStorage(app) for i, app in enumerate(apps)}
    for ci, (ai, score) in claimed.items():
        _nid, path, size, files, display = candidates[ci]
        out[ai].associations.append(AppAssociation(
            path=path, size_bytes=size, file_count=files, confidence=score,
            reason=f"Product folder '{display}' matches distinctive name tokens of this app; "
                   "the vendor may bundle other products here.", kind="data"))

    # Install locations reported by the OS: strongest signal, measured from the index.
    for ai, app in enumerate(apps):
        if not app.install_location:
            continue
        hit = idx.node_at_path(root, app.install_location)
        if hit is None:
            continue
        node_id, is_dir = hit
        files, size, _alloc = idx.node_size(node_id) if is_dir else (1, 0, None)
        if size <= 0:
            continue
        out[ai].associations.append(AppAssociation(
            path=app.install_location, size_bytes=size, file_count=files, confidence=0.95,
            reason="Install location reported by the operating system; measured from the index.",
            kind="install"))
    return list(out.values())


def inventory(db, root: str | None) -> list[AppStorage]:
    apps = installed_apps()
    return associate_apps(db, root, apps) if root else [AppStorage(a) for a in apps]
