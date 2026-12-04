"""Evidence/recommendation data model shared by every future analyzer.

Confidence is NOT a statistical probability. It is a fixed, documented trust level for the
rule that produced the finding (how reliably that pattern means "disposable"), reduced when
extra conditions are unverified. Recommendations are advisory: nothing in this module acts
on files.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import Enum

from ..core.formatting import human_size


class Classification(str, Enum):
    SAFE = "SAFE TO CLEAN"
    REVIEW = "REVIEW REQUIRED"
    PROTECTED = "PROTECTED"


@dataclass
class Recommendation:
    path: str
    kind: str                       # "directory" | "file"
    size_bytes: int
    allocated_bytes: int | None
    file_count: int
    classification: Classification
    confidence: float
    rule_id: str
    title: str
    explanation: str
    risks: str
    action: str
    evidence: list[str] = field(default_factory=list)

    def evidence_json(self) -> str:
        return json.dumps(self.evidence)

    @property
    def size_text(self) -> str:
        return human_size(self.size_bytes)
