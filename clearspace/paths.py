import os
import sys
from pathlib import Path


def data_dir() -> Path:
    """Directory for CLEARSPACE's own database. `CLEARSPACE_DATA_DIR` overrides it for
    development, demos and tests so a real profile is never touched."""
    override = os.environ.get("CLEARSPACE_DATA_DIR")
    if override:
        d = Path(override).expanduser()
    else:
        base = os.environ.get("LOCALAPPDATA") if sys.platform == "win32" else None
        d = Path(base or Path.home() / ".local" / "share") / "CLEARSPACE"
    d.mkdir(parents=True, exist_ok=True)
    return d


def database_path() -> Path:
    """`CLEARSPACE_DB` points at one database file; otherwise the file lives in data_dir()."""
    override = os.environ.get("CLEARSPACE_DB")
    if override:
        path = Path(override).expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        return path
    return data_dir() / "clearspace.db"
