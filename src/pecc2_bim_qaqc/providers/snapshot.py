"""Offline snapshot provider. Never represents data as a live run."""
from __future__ import annotations

import json
from pathlib import Path

from ..models import AssetRecord, PropState, PropValue, Snapshot
from .base import SnapshotError

SUPPORTED_SCHEMA = "1"
_REQUIRED = ("schema_version", "acquired_at", "document_name", "complete", "assets")


class SnapshotProvider:
    def __init__(self, path: str | Path):
        self.path = Path(path)

    def load(self) -> Snapshot:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError as e:
            raise SnapshotError(f"snapshot not found: {self.path}") from e
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            raise SnapshotError(f"snapshot unreadable: {e}") from e
        if not isinstance(raw, dict):
            raise SnapshotError("snapshot root must be an object")
        missing = [k for k in _REQUIRED if k not in raw]
        if missing:
            raise SnapshotError(f"missing fields: {', '.join(missing)}")
        if raw["schema_version"] != SUPPORTED_SCHEMA:
            raise SnapshotError(f"unsupported schema_version {raw['schema_version']!r}")
        if raw["complete"] is not True:
            raise SnapshotError("snapshot flagged incomplete (partial export)")
        assets, seen = [], set()
        for i, a in enumerate(raw["assets"]):
            aid = a.get("asset_id")
            if not aid:
                raise SnapshotError(f"asset #{i} has no asset_id")
            if aid in seen:
                raise SnapshotError(f"duplicate asset_id {aid!r}")
            seen.add(aid)
            props = {}
            for name, p in (a.get("props") or {}).items():
                state = PropState(p.get("state", "value"))
                val = p.get("value", "") or ""
                if state is PropState.VALUE and not str(val).strip():
                    state = PropState.BLANK
                props[name] = PropValue(state, str(val))
            assets.append(AssetRecord(aid, a.get("tree_path", ""), a.get("label", ""), props))
        return Snapshot(
            schema_version=raw["schema_version"],
            source_mode="offline_snapshot",  # always, regardless of file content
            acquired_at=raw["acquired_at"],
            document_name=raw["document_name"],
            units=raw.get("units"),
            complete=True,
            assets=assets,
            meta=raw.get("meta", {}),
        )
