import csv
import json
from pathlib import Path

import pytest

from pecc2_bim_qaqc.cli import main
from pecc2_bim_qaqc.models import AssetRecord, Status
from pecc2_bim_qaqc.providers import SnapshotProvider
from pecc2_bim_qaqc.review import build_findings
from pecc2_bim_qaqc.rules import load_profile, run_rules

ROOT = Path(__file__).resolve().parents[2]
FX = ROOT / "tests" / "fixtures"
PROFILE = ROOT / "config" / "profiles" / "om4-working.json"


def run(snap, profile=None, manual=None):
    prof = profile or load_profile(PROFILE)
    r = run_rules(snap, prof, manual)
    return {x.rule_id: x for x in r.results}, r, prof


def ok():
    return SnapshotProvider(FX / "snapshot_ok.json").load()


def test_g01_pass_missing_and_unconfirmed():
    s = ok()
    assert run(s)[0]["G01-MANIFEST"].result is Status.PASS
    s.meta["manifest"]["submitted"] = ["notes.pdf"]
    r = run(s)[0]["G01-MANIFEST"]
    assert r.failed_ids == ["missing:OMON-CO2.nwd", "missing_ext:.nwd"]
    assert r.result is Status.UNVERIFIED  # working basis -> no hard FAIL
    s.meta = {}
    assert run(s)[0]["G01-MANIFEST"].result is Status.UNVERIFIED  # no confirmed list


def test_g02_om4_pattern_accepts_example_and_flags_old_name():
    s = ok()
    s.document_name = "OM4-P2-CD-BIM-QJA-ME-0001.nwd"
    assert run(s)[0]["G02-FILENAME"].result is Status.PASS
    s.document_name = "OMON-CO2-261125.nwd"
    r = run(s)[0]["G02-FILENAME"]
    assert r.failed_ids == ["OMON-CO2-261125.nwd"]
    assert r.result is Status.UNVERIFIED  # pattern basis is 'working'


def test_g02_pending_pattern_is_unverified_then_checks():
    s = ok()
    prof0 = load_profile(PROFILE)
    next(x for x in prof0["rules"] if x["rule_id"] == "G02-FILENAME")["pattern"] = "TBD"
    assert run(s, prof0)[0]["G02-FILENAME"].result is Status.UNVERIFIED
    prof = load_profile(PROFILE)
    g = next(x for x in prof["rules"] if x["rule_id"] == "G02-FILENAME")
    g.update(pattern=r"OMON-.*\.nwd", requirement_status="approved")
    assert run(s, prof)[0]["G02-FILENAME"].result is Status.FAIL  # SYNTHETIC.nwd
    s.document_name = "OMON-CO2-261125.nwd"
    assert run(s, prof)[0]["G02-FILENAME"].result is Status.PASS


def test_g04_copied_and_repeated_names():
    s = ok()
    s.assets.append(AssetRecord("A3", "0/9", "Pipe - Copy"))
    s.assets.append(AssetRecord("A4", "0/9", "Pipe - Copy"))
    s.assets.append(AssetRecord("A5", "0/8", "Valve (2)"))
    r = run(s)[0]
    assert r["G04-COPYNAMES"].failed_ids == ["A3", "A4", "A5"]
    assert r["G04-REPEAT"].failed_ids == ["A3", "A4"]  # same parent only


def test_manual_gates_unverified_until_reviewer_evidence():
    s = ok()
    assert run(s)[0]["G05-MANUAL"].result is Status.UNVERIFIED
    m = {"G05-MANUAL": {"result": "PASS", "evidence": "GA-101", "reviewer": "V"}}
    assert run(s, manual=m)[0]["G05-MANUAL"].result is Status.PASS


@pytest.mark.parametrize("m", [
    {"result": "PASS", "reviewer": "V"},                 # no evidence
    {"result": "N/A", "reviewer": "V"},                  # no explanation
    {"result": "PASS", "evidence": "x"},                 # no reviewer
    {"result": "UNVERIFIED", "evidence": "x", "reviewer": "V"},
])
def test_manual_rejects_incomplete(m):
    with pytest.raises(ValueError):
        run(ok(), manual={"G06-MANUAL": m})


def bad_findings(decisions=None):
    snap = SnapshotProvider(FX / "snapshot_bad.json").load()
    _, r, prof = run(snap)
    return r, prof, build_findings(r, prof, decisions)


def test_findings_group_per_rule_and_label_basis_question():
    _, _, fs = bad_findings()
    by = {f.finding_id: f for f in fs}
    assert by["F-G07-ID5"].kind == "basis_question"
    assert by["F-G07-ID5"].scope_count == 1
    assert not any(f.comment_eligible for f in fs)


def test_decision_rules():
    d = {"findings": {"F-G07-ID5": {"decision": "confirm", "reviewer": "V"}}}
    f = {x.finding_id: x for x in bad_findings(d)[2]}["F-G07-ID5"]
    assert f.comment_eligible and f.final_severity == "Major"
    for bad in ({"decision": "omit", "reviewer": "V"},                       # omit w/o reason
                {"decision": "confirm", "reviewer": "V", "severity": "Minor"},  # sev change w/o reason
                {"decision": "confirm"},                                      # no reviewer
                {"decision": "approve", "reviewer": "V"}):
        with pytest.raises(ValueError):
            bad_findings({"findings": {"F-G07-ID5": bad}})
    with pytest.raises(ValueError, match="unknown"):
        bad_findings({"findings": {"F-NOPE": {"decision": "confirm", "reviewer": "V"}}})


def test_cli_end_to_end_draft_only_confirmed(tmp_path):
    docx = pytest.importorskip("docx")
    dec = tmp_path / "d.json"
    dec.write_text(json.dumps({"findings": {
        "F-G07-ID5": {"decision": "confirm", "reviewer": "Văn"},
        "F-G07-TAGUNQ": {"decision": "omit", "reviewer": "Văn", "reason": "đã trao đổi"}}},
        ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "out"
    rc = main(["run", str(PROFILE), "--snapshot", str(FX / "snapshot_bad.json"), "--out", str(out),
               "--decisions", str(dec), "--rev", "A"])
    assert rc == 0
    d = next(out.iterdir())
    doc = docx.Document(d / "comment_sheet_DRAFT.docx")
    rows = doc.tables[0].rows
    assert len(rows) == 2  # header + 1 confirmed only
    cells = [c.text for c in rows[1].cells]
    assert cells[6] == "O" and cells[5] == "" and cells[7] == "" and cells[3] == "A"
    assert "DRAFT" in doc.paragraphs[0].text
    with (d / "findings.csv").open(encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    assert {r["finding_id"]: r["comment_eligible"] for r in rows}["F-G07-TAGUNQ"] == "False"
    assert (d / "run_manifest.json").exists() and (d / "qaqc_checklist.csv").exists()


def test_cli_no_confirmed_means_no_docx_and_errors_return_2(tmp_path, capsys):
    out = tmp_path / "out"
    assert main(["run", str(PROFILE), "--snapshot", str(FX / "snapshot_bad.json"), "--out", str(out)]) == 0
    assert not list(next(out.iterdir()).glob("*.docx"))
    assert main(["run", str(PROFILE), "--snapshot", str(tmp_path / "missing.json"), "--out", str(out)]) == 2
