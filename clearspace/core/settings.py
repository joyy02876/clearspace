"""User preferences, stored as one JSON value in the settings table."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field

from .database import Database

_KEY = "app_settings"
_THEMES = {"dark", "light"}


@dataclass
class AppSettings:
    theme: str = "dark"
    exclusions: list[str] = field(default_factory=list)
    duplicate_min_mb: int = 1
    last_root: str = ""


def _clamp(value: object, low: int, high: int, default: int) -> int:
    try:
        return max(low, min(high, int(value)))
    except (TypeError, ValueError):
        return default


def load_settings(db: Database) -> AppSettings:
    raw = db.get_setting(_KEY)
    if not raw:
        return AppSettings()
    try:
        data = json.loads(raw)
    except ValueError:
        return AppSettings()
    if not isinstance(data, dict):
        return AppSettings()
    theme = str(data.get("theme", "dark"))
    exclusions = data.get("exclusions", [])
    return AppSettings(
        theme=theme if theme in _THEMES else "dark",
        exclusions=[str(x) for x in exclusions if str(x).strip()]
        if isinstance(exclusions, list) else [],
        duplicate_min_mb=_clamp(data.get("duplicate_min_mb", 1), 1, 1024, 1),
        last_root=str(data.get("last_root", "")),
    )


def save_settings(db: Database, settings: AppSettings) -> None:
    db.set_setting(_KEY, json.dumps(asdict(settings)))
