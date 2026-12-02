from __future__ import annotations

from typing import Protocol

from ..models import Snapshot


class SnapshotError(ValueError):
    """Snapshot is malformed, incomplete or unsupported."""


class ModelDataProvider(Protocol):
    def load(self) -> Snapshot: ...
