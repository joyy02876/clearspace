"""Recommendation engine (read-only, advisory).

Pipeline: candidates from the index -> rule match -> protection veto -> overlap merge ->
persist. Rules can only ever ADD caution: the veto runs after rule matching and cannot be
overridden. Unknown folders produce nothing ("never pretend to know").
"""
from __future__ import annotations

import re
import time

from ..core.database import Database
from ..core.formatting import human_size
from ..core.index import FileIndex
from ..evidence.models import Classification, Recommendation
from .rules import (
    DEFAULT_SYSTEM_ZONES,
    DIR_RULES,
    INSTALLER_EXTS,
    INSTALLER_MIN_AGE_DAYS,
    INSTALLER_MIN_BYTES,
    RULE_NAMES,
    norm,
)

MAX_INSTALLERS = 200


def analyze(db: Database, root: str, now: float | None = None,
            system_zone_patterns: tuple[str, ...] = DEFAULT_SYSTEM_ZONES) -> list[Recommendation]:
    idx = FileIndex(db)
    root_id = idx.root_id(root)
    if root_id is None:
        return []
    now = time.time() if now is None else now
    zones = [re.compile(p) for p in system_zone_patterns]
    memo: dict = {}
    recs: list[Recommendation] = []

    for node_id, parent_id, name in idx.find_dirs(root_id, set(RULE_NAMES)):
        path = idx.node_path(node_id, memo)
        n = norm(path)
        lname = name.lower()
        for rule in DIR_RULES:
            if lname not in rule.names or not rule.pattern.search(n):
                continue
            evidence = [f"Path matches known location: {rule.title}"]
            if rule.sibling_any:
                if not idx.has_child(parent_id, rule.sibling_any):
                    break  # looks similar but required marker is missing: stay silent
                evidence.append(f"Project marker found next to it: {' / '.join(rule.sibling_any)}")
            if rule.child_any:
                if not idx.has_child(node_id, rule.child_any):
                    break
                evidence.append(f"Environment marker found inside: {' / '.join(rule.child_any)}")
            files, size, alloc = idx.subtree_stats(node_id)
            if files == 0:
                break
            evidence.append(f"{files:,} files, {human_size(size)} (logical size)")
            cls, conf, why, risks, action = (rule.classification, rule.confidence, rule.explanation,
                                             rule.risks, rule.action)
            if not rule.allows_system_zone and any(z.search(n) for z in zones):
                cls, conf = Classification.PROTECTED, 0.95
                why = f"Located in a protected system location. {rule.explanation}"
                risks, action = "Modifying system locations can break Windows or installed programs.", \
                    "CLEARSPACE will not recommend cleaning here."
                evidence.append("Protection veto: system location")
            recs.append(Recommendation(
                path=path, kind="directory", size_bytes=size, allocated_bytes=alloc, file_count=files,
                classification=cls, confidence=conf, rule_id=rule.id, title=rule.title,
                explanation=f"Potentially removable: {human_size(size)}. {why}",
                risks=risks, action=action, evidence=evidence))
            break

    recs += _installers(idx, root_id, now, memo, zones)
    recs = _merge_overlaps(recs)
    recs.sort(key=lambda r: r.size_bytes, reverse=True)
    return recs


def _installers(idx: FileIndex, root_id: int, now: float, memo: dict, zones: list) -> list[Recommendation]:
    out: list[Recommendation] = []
    cutoff_ns = int((now - INSTALLER_MIN_AGE_DAYS * 86400) * 1e9)
    for fid, _pid, name, size, mtime_ns in idx.files_with_extensions(root_id, INSTALLER_EXTS, INSTALLER_MIN_BYTES):
        path = idx.node_path(fid, memo)
        n = norm(path)
        if "/downloads/" not in n or mtime_ns > cutoff_ns or any(z.search(n) for z in zones):
            continue
        age_days = int((now - mtime_ns / 1e9) // 86400)
        out.append(Recommendation(
            path=path, kind="file", size_bytes=size, allocated_bytes=None, file_count=1,
            classification=Classification.REVIEW, confidence=0.50, rule_id="old_installer",
            title="Old installer in Downloads",
            explanation=f"Potentially removable: {human_size(size)}. Installers are often only needed once, "
                        "but CLEARSPACE has not checked whether this program is installed or still wanted.",
            risks="You may need it to reinstall the program offline; it may be the only copy of that version.",
            action="Review it; delete if you can re-download it or no longer use the program.",
            evidence=[f"Installer file type in a Downloads folder, last modified {age_days} days ago",
                      f"Size {human_size(size)}", "Age alone is not proof it is unneeded"]))
    out.sort(key=lambda r: r.size_bytes, reverse=True)
    return out[:MAX_INSTALLERS]


def _merge_overlaps(recs: list[Recommendation]) -> list[Recommendation]:
    """Drop a recommendation nested inside another so recoverable space is never double-counted.
    The outer (broader, hence more cautious) item is kept."""
    kept: list[Recommendation] = []
    kept_norm: list[str] = []
    for r in sorted(recs, key=lambda x: len(x.path)):
        n = norm(r.path)
        if any(n.startswith(k + "/") for k in kept_norm):
            continue
        kept.append(r)
        kept_norm.append(n)
    return kept


def save_recommendations(db: Database, root: str, recs: list[Recommendation]) -> None:
    idx = FileIndex(db)
    root_id = idx.root_id(root)
    if root_id is None:
        return
    with db.conn:
        db.conn.execute("DELETE FROM recommendations WHERE root_id=?", (root_id,))
        db.conn.executemany(
            "INSERT INTO recommendations(root_id,path,kind,size_bytes,allocated_bytes,file_count,"
            "classification,confidence,rule_id,title,explanation,risks,action,evidence,created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [(root_id, r.path, r.kind, r.size_bytes, r.allocated_bytes, r.file_count, r.classification.value,
              r.confidence, r.rule_id, r.title, r.explanation, r.risks, r.action, r.evidence_json(),
              time.time()) for r in recs])


def load_recommendations(db: Database, root: str) -> list[Recommendation]:
    import json
    idx = FileIndex(db)
    root_id = idx.root_id(root)
    if root_id is None:
        return []
    rows = db.conn.execute(
        "SELECT path,kind,size_bytes,allocated_bytes,file_count,classification,confidence,rule_id,title,"
        "explanation,risks,action,evidence FROM recommendations WHERE root_id=? ORDER BY size_bytes DESC",
        (root_id,)).fetchall()
    return [Recommendation(r[0], r[1], r[2], r[3], r[4], Classification(r[5]), r[6], r[7], r[8], r[9],
                           r[10], r[11], json.loads(r[12])) for r in rows]


def summarize(recs: list[Recommendation]) -> dict[Classification, tuple[int, int]]:
    """classification -> (items, bytes). PROTECTED bytes are informational, never 'recoverable'."""
    out = {c: (0, 0) for c in Classification}
    for r in recs:
        n, b = out[r.classification]
        out[r.classification] = (n + 1, b + r.size_bytes)
    return out
