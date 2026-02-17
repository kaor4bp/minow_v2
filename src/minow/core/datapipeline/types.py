from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass(slots=True)
class SpoolResult:
    total_bytes: int = 0
    in_memory: bytes | None = None
    file_path: Path | None = None


@dataclass(slots=True)
class JsonMatchResult:
    matched_rule_ids: list[str] = field(default_factory=list)
    rejected_rule_ids: list[str] = field(default_factory=list)
    hard_failed_rule_ids: list[str] = field(default_factory=list)
    parse_error: str | None = None
