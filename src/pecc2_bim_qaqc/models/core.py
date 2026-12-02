from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Status(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    UNVERIFIED = "UNVERIFIED"
    NA = "N/A"


class PropState(str, Enum):
    VALUE = "value"
    BLANK = "blank"
    ABSENT = "absent"
    ERROR = "read_error"


@dataclass(frozen=True)
class PropValue:
    state: PropState
    value: str = ""


@dataclass
class AssetRecord:
    asset_id: str
    tree_path: str
    label: str = ""
    props: dict[str, PropValue] = field(default_factory=dict)

    def get(self, name: str) -> PropValue:
        return self.props.get(name, PropValue(PropState.ABSENT))


@dataclass
class Snapshot:
    schema_version: str
    source_mode: str  # live_mcp | offline_snapshot
    acquired_at: str
    document_name: str
    units: str | None
    complete: bool
    assets: list[AssetRecord]
    meta: dict = field(default_factory=dict)


@dataclass
class RuleResult:
    rule_id: str
    gate: str
    name: str
    result: Status
    applicable: int
    checked: int
    failed: int
    unverified: int
    reason: str
    requirement_status: str
    failed_ids: list[str] = field(default_factory=list)


@dataclass
class ReviewRun:
    source_mode: str
    acquired_at: str
    document_name: str
    profile_id: str
    profile_version: str
    results: list[RuleResult]
    limitations: list[str]
