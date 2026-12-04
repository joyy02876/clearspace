"""User-configured scan exclusions.

Patterns are matched case-insensitively against the forward-slash form of the full path.
- A pattern containing a separator is matched against the whole path (glob) and also acts as
  a prefix, so ``/Users/me/Vault`` skips the folder and everything below it.
- A bare pattern (no separator) is matched against the entry name only, e.g. ``*.iso``.

Exclusions are applied during traversal. They cannot be used to skip the scan root itself.
"""
from __future__ import annotations

from collections.abc import Iterable
from fnmatch import fnmatch


def normalize(path: str) -> str:
    return path.replace("\\", "/").rstrip("/").lower()


def compile_exclusions(patterns: Iterable[str]):
    cleaned = [normalize(p.strip()) for p in patterns if p and p.strip()]
    if not cleaned:
        return None

    def excluded(path: str) -> bool:
        p = normalize(path)
        name = p.rsplit("/", 1)[-1]
        for pattern in cleaned:
            if "/" in pattern:
                if fnmatch(p, pattern) or p.startswith(pattern + "/"):
                    return True
            elif fnmatch(name, pattern):
                return True
        return False

    return excluded
