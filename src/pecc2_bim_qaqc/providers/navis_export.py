"""Provider for Navis MCP export_tree CSV pairs (tree + long-form props) plus a manifest.

The pair carries no document identity or units, so a manifest JSON is required:
{"document_name", "acquired_at", "units", "is_modified", "model_guid", "root",
 "to_meter", "acquisition": "mcp_export"}.
Each group also gets '@name' (tree node name) as a pseudo-property: for RVM/PDMS
sources the node name is the only tag-like value. Reading files never proves a live run, so source_mode is always 'offline_export'.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

from ..models import AssetRecord, PropState, PropValue, Snapshot
from .base import SnapshotError

TREE_COLS = ("path", "depth", "name", "class", "instance_guid", "has_geometry", "hidden",
             "child_count")
PROPS_COLS = ("path", "item_name", "category", "property", "value")
MANIFEST_REQ = ("document_name", "acquired_at", "units")


def _read(path: Path, required: tuple[str, ...]):
    try:
        fh = path.open(newline="", encoding="utf-8-sig")
    except OSError as e:
        raise SnapshotError(f"cannot open {path}: {e}") from e
    with fh:
        r = csv.reader(fh)
        try:
            header = next(r)
        except StopIteration:
            raise SnapshotError(f"{path.name}: empty file") from None
        miss = [c for c in required if c not in header]
        if miss:
            raise SnapshotError(f"{path.name}: missing columns {miss}")
        idx = {c: i for i, c in enumerate(header)}
        for n, row in enumerate(r, 2):
            if len(row) != len(header):
                raise SnapshotError(f"{path.name}: row {n} has {len(row)} cells, "
                                    f"expected {len(header)} (partial write?)")
            yield idx, row


class NavisExportProvider:
    """Asset groups = tree nodes selected by explicit paths or by depth + name filter."""

    def __init__(self, tree_csv, props_csv, manifest_json, *, group_paths=None,
                 group_depth=None, group_parents=None, require_children=True):
        if not group_paths and group_depth is None and not group_parents:
            raise SnapshotError("asset group selection required (group_paths or group_depth);"
                                " it must be reviewer-confirmed, not inferred")
        self.tree, self.props, self.manifest = map(Path, (tree_csv, props_csv, manifest_json))
        self.group_paths = set(group_paths or [])
        self.group_depth = group_depth
        self.group_parents = set(group_parents or [])  # select direct children of these
        self.require_children = require_children

    def _manifest(self) -> dict:
        try:
            m = json.loads(self.manifest.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            raise SnapshotError(f"manifest unreadable: {e}") from e
        miss = [k for k in MANIFEST_REQ if not m.get(k)]
        if miss:
            raise SnapshotError(f"manifest missing {miss}")
        return m

    def load(self) -> Snapshot:
        m = self._manifest()
        groups: dict[str, AssetRecord] = {}
        seen_paths = set()
        for idx, row in _read(self.tree, TREE_COLS):
            p = row[idx["path"]]
            if p in seen_paths:
                raise SnapshotError(f"duplicate path {p!r} in tree")
            seen_paths.add(p)
            parent = p.rsplit("/", 1)[0] if "/" in p else ""
            sel = p in self.group_paths or parent in self.group_parents or (
                self.group_depth is not None and int(row[idx["depth"]]) == self.group_depth)
            if sel and self.require_children and int(row[idx["child_count"]] or 0) == 0:
                sel = False  # leaves/primitives are not asset groups
            if sel:
                name = row[idx["name"]]
                groups[p] = AssetRecord(p, p, name, {
                    "@name": PropValue(PropState.VALUE if name.strip() else PropState.BLANK, name)})
        missing = self.group_paths - set(groups)
        if missing:
            raise SnapshotError(f"group_paths not found in tree: {sorted(missing)}")
        per_cat: dict[str, dict[str, set]] = {}
        for idx, row in _read(self.props, PROPS_COLS):
            a = groups.get(row[idx["path"]])
            if a is None:
                continue
            key = f"{row[idx['category']]}/{row[idx['property']]}"
            val = row[idx["value"]]
            a.props[key] = PropValue(PropState.VALUE if val.strip() else PropState.BLANK, val)
            per_cat.setdefault(a.asset_id, {}).setdefault(row[idx["property"]], set()).add(key)
        for aid, byname in per_cat.items():  # bare alias only when unambiguous
            for name, keys in byname.items():
                if len(keys) == 1 and name not in groups[aid].props:
                    groups[aid].props[name] = groups[aid].props[next(iter(keys))]
        meta = {k: m[k] for k in m if k not in MANIFEST_REQ}
        meta["manifest"] = m.get("manifest", {})
        meta["group_selection"] = {"paths": sorted(self.group_paths), "depth": self.group_depth,
                                   "parents": sorted(self.group_parents)}
        return Snapshot("1", "offline_export", m["acquired_at"], m["document_name"],
                        m["units"], True, list(groups.values()), meta)
