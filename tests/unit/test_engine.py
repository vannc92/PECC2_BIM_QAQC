import json
from pathlib import Path

import pytest

from pecc2_bim_qaqc.models import Status
from pecc2_bim_qaqc.providers import SnapshotError, SnapshotProvider
from pecc2_bim_qaqc.rules import load_profile, run_rules

ROOT = Path(__file__).resolve().parents[2]
FX = ROOT / "tests" / "fixtures"
PROFILE = ROOT / "config" / "profiles" / "om4-working.json"


def res(snap_file, profile=None):
    snap = SnapshotProvider(FX / snap_file).load()
    run = run_rules(snap, profile or load_profile(PROFILE))
    return {r.rule_id: r for r in run.results}, run


def test_ok_snapshot_passes_and_is_labeled_offline():
    r, run = res("snapshot_ok.json")
    assert r["G07-ID5"].result is Status.PASS
    assert r["G07-TAGUNQ"].result is Status.PASS
    assert run.source_mode == "offline_snapshot"
    assert any("not a live" in x for x in run.limitations)


def test_working_basis_never_hard_fails():
    r, _ = res("snapshot_bad.json")
    assert r["G07-ID5"].result is Status.UNVERIFIED  # basis 'working'
    assert r["G07-ID5"].failed_ids == ["A2"]
    assert r["G07-TAGUNQ"].failed_ids == ["A1", "A2"]


def test_approved_basis_fails():
    prof = load_profile(PROFILE)
    for rule in prof["rules"]:
        rule["requirement_status"] = "approved"
    r, _ = res("snapshot_bad.json", prof)
    assert r["G07-ID5"].result is Status.FAIL
    assert r["G07-ID5"].unverified == 1  # read_error asset not counted as pass/fail


def test_units_unknown_is_unverified_not_pass():
    snap = SnapshotProvider(FX / "snapshot_ok.json").load()
    snap.units = None
    run = run_rules(snap, load_profile(PROFILE))
    assert {r.rule_id: r for r in run.results}["G03-UNITS"].result is Status.UNVERIFIED


def test_empty_scope_is_na_not_pass():
    snap = SnapshotProvider(FX / "snapshot_ok.json").load()
    snap.assets = []
    run = run_rules(snap, load_profile(PROFILE))
    assert {r.rule_id: r for r in run.results}["G07-ID5"].result is Status.NA


def test_deterministic():
    a = [r.__dict__ for r in res("snapshot_bad.json")[1].results]
    b = [r.__dict__ for r in res("snapshot_bad.json")[1].results]
    assert a == b


@pytest.mark.parametrize("mutate,msg", [
    (lambda d: d.update(complete=False), "incomplete"),
    (lambda d: d.update(schema_version="9"), "unsupported"),
    (lambda d: d.pop("assets"), "missing"),
    (lambda d: d["assets"].append(d["assets"][0]), "duplicate"),
])
def test_invalid_snapshots_rejected(tmp_path, mutate, msg):
    d = json.loads((FX / "snapshot_ok.json").read_text())
    mutate(d)
    p = tmp_path / "s.json"
    p.write_text(json.dumps(d))
    with pytest.raises(SnapshotError, match=msg):
        SnapshotProvider(p).load()


def test_corrupt_and_missing_file(tmp_path):
    p = tmp_path / "s.json"
    p.write_bytes(b"\xff\xfe not json")
    with pytest.raises(SnapshotError):
        SnapshotProvider(p).load()
    with pytest.raises(SnapshotError):
        SnapshotProvider(tmp_path / "nope.json").load()


def test_live_claim_in_file_is_ignored(tmp_path):
    d = json.loads((FX / "snapshot_ok.json").read_text())
    d["source_mode"] = "live_mcp"
    p = tmp_path / "s.json"
    p.write_text(json.dumps(d))
    assert SnapshotProvider(p).load().source_mode == "offline_snapshot"


def test_blank_and_unicode_values(tmp_path):
    d = json.loads((FX / "snapshot_ok.json").read_text())
    d["assets"][0]["props"]["Description"] = {"state": "value", "value": "   "}
    d["assets"][1]["props"]["Description"] = {"state": "value", "value": "Bình CO₂"}
    p = tmp_path / "s.json"
    p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    snap = SnapshotProvider(p).load()
    run = run_rules(snap, load_profile(PROFILE))
    assert {r.rule_id: r for r in run.results}["G07-ID5"].failed_ids == ["A1"]
