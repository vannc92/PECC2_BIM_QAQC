import csv
import json
from pathlib import Path

import pytest

from pecc2_bim_qaqc.models import PropState
from pecc2_bim_qaqc.providers import NavisExportProvider, SnapshotError

TREE = ["path", "depth", "name", "class", "instance_guid", "has_geometry", "hidden", "child_count"]
PROPS = ["path", "item_name", "category", "property", "value"]


def write(p, header, rows, eol="\r\n"):
    with open(p, "w", newline="", encoding="utf-8-sig") as f:
        csv.writer(f, lineterminator=eol).writerows([header, *rows])


@pytest.fixture
def files(tmp_path):
    write(tmp_path / "t.csv", TREE, [
        ["0/1/0/0", 0, "/N2-AREA", "Group", "", "False", "False", 2],
        ["0/1/0/0/0", 1, "/N2-BRANCH-A", "Group", "", "False", "False", 1],
        ["0/1/0/0/0/0", 2, "VALVE 1", "Group", "", "True", "False", 0],
        ["0/1/0/0/1", 1, "/N2-BRANCH-B", "Group", "", "False", "False", 1],
        ["0/1/0/0/1/0", 2, "PIPE Bình", "Group", "", "True", "False", 0]])
    write(tmp_path / "p.csv", PROPS, [
        ["0/1/0/0/0", "/N2-BRANCH-A", "Item", "Name", "/N2-BRANCH-A"],
        ["0/1/0/0/0", "/N2-BRANCH-A", "Item", "Description", ""],
        ["0/1/0/0/0", "/N2-BRANCH-A", "Material", "Name", "Steel"],
        ["0/1/0/0/0/0", "VALVE 1", "Item", "Name", "VALVE 1"]])
    (tmp_path / "m.json").write_text(json.dumps({
        "document_name": "OMON-CO2.nwd", "acquired_at": "2026-12-02T15:10:04+07:00",
        "units": "Feet", "is_modified": True}))
    return tmp_path


def prov(f, **kw):
    kw.setdefault("group_depth", 1)
    return NavisExportProvider(f / "t.csv", f / "p.csv", f / "m.json", **kw)


def test_groups_by_depth_leaves_excluded_and_never_live(files):
    s = prov(files).load()
    assert [a.asset_id for a in s.assets] == ["0/1/0/0/0", "0/1/0/0/1"]
    assert s.source_mode == "offline_export" and s.units == "Feet"
    assert s.meta["is_modified"] is True
    assert s.assets[1].label == "/N2-BRANCH-B"


def test_prop_states_and_ambiguous_bare_alias(files):
    a = prov(files).load().assets[0]
    assert a.props["Item/Description"].state is PropState.BLANK
    assert a.props["Item/Name"].value == "/N2-BRANCH-A"
    assert "Name" not in a.props  # Item/Name vs Material/Name -> ambiguous
    assert "Description" in a.props


def test_explicit_paths_and_missing_path(files):
    s = prov(files, group_depth=None, group_paths=["0/1/0/0"]).load()
    assert [a.asset_id for a in s.assets] == ["0/1/0/0"]
    with pytest.raises(SnapshotError, match="not found"):
        prov(files, group_depth=None, group_paths=["9/9"]).load()


def test_selection_is_mandatory(files):
    with pytest.raises(SnapshotError, match="reviewer-confirmed"):
        NavisExportProvider(files / "t.csv", files / "p.csv", files / "m.json")


def test_rejects_partial_row_missing_cols_and_bad_manifest(files):
    with open(files / "t.csv", "a", encoding="utf-8") as f:
        f.write("0/1/0/0/9,1,x\r\n")
    with pytest.raises(SnapshotError, match="partial"):
        prov(files).load()
    write(files / "t.csv", ["path", "name"], [["a", "b"]])
    with pytest.raises(SnapshotError, match="missing columns"):
        prov(files).load()
    (files / "m.json").write_text("{}")
    with pytest.raises(SnapshotError, match="manifest missing"):
        prov(files).load()


def test_cli_run_from_export_pair(files, tmp_path):
    from pathlib import Path

    from pecc2_bim_qaqc.cli import main
    prof = Path(__file__).resolve().parents[2] / "config" / "profiles" / "om4-working.json"
    out = tmp_path / "o"
    assert main(["run", str(prof), "--tree", str(files / "t.csv"), "--props", str(files / "p.csv"),
                 "--manifest", str(files / "m.json"), "--group-depth", "1", "--out", str(out)]) == 0
    m = json.loads((next(out.iterdir()) / "run_manifest.json").read_text(encoding="utf-8"))
    assert m["source_mode"] == "offline_export"
    assert main(["run", str(prof), "--tree", "x", "--out", str(out)]) == 2


def test_group_parent_selection_and_name_pseudo_prop(files):
    s = prov(files, group_depth=None, group_parents=["0/1/0/0"]).load()
    assert [a.asset_id for a in s.assets] == ["0/1/0/0/0", "0/1/0/0/1"]
    assert s.assets[0].props["@name"].value == "/N2-BRANCH-A"


def test_zero_checked_is_unverified_not_pass(files):
    from pecc2_bim_qaqc.models import AssetRecord, Status
    from pecc2_bim_qaqc.providers import SnapshotProvider
    from pecc2_bim_qaqc.rules import load_profile, run_rules
    root = Path(__file__).resolve().parents[2]
    snap = SnapshotProvider(root / "tests" / "fixtures" / "snapshot_ok.json").load()
    snap.assets = [AssetRecord("X", "0/1", "n")]  # no tag props at all
    res = {r.rule_id: r for r in run_rules(snap, load_profile(root / "config/profiles/om4-working.json")).results}
    assert res["G07-TAGUNQ"].result is Status.UNVERIFIED
