from __future__ import annotations

import csv
import dataclasses
import json
from pathlib import Path

from ..models import ReviewRun
from ..review import Finding


def _w_csv(path: Path, header: list[str], rows: list[list]) -> None:
    with path.open("w", newline="", encoding="utf-8-sig") as fh:  # BOM: Excel-friendly
        w = csv.writer(fh)
        w.writerow(header)
        w.writerows(rows)


def export_all(run: ReviewRun, findings: list[Finding], profile: dict, out: Path,
               rev: str = "pending") -> list[str]:
    rules = {r["rule_id"]: r for r in profile["rules"]}
    out.mkdir(parents=True, exist_ok=False)  # never overwrite
    written = ["run_manifest.json"]
    (out / "run_manifest.json").write_text(
        json.dumps(dataclasses.asdict(run), indent=2, ensure_ascii=False, default=str),
        encoding="utf-8")

    rows = []
    for r in run.results:
        ru = rules[r.rule_id]
        rows.append([r.gate, r.rule_id, r.name, ru.get("basis_document", ""),
                     ru.get("basis_section", ""), r.requirement_status, r.result.value,
                     r.applicable, r.checked, r.failed, r.unverified, r.reason])
    _w_csv(out / "qaqc_checklist.csv",
           ["gate", "rule_id", "criterion", "basis_document", "basis_section",
            "requirement_status", "result", "applicable", "checked", "failed",
            "unverified", "reason"], rows)
    written.append("qaqc_checklist.csv")

    (out / "findings.json").write_text(
        json.dumps([dataclasses.asdict(f) for f in findings], indent=2, ensure_ascii=False),
        encoding="utf-8")
    _w_csv(out / "findings.csv",
           ["finding_id", "gate", "kind", "scope_count", "proposed_severity", "decision",
            "final_severity", "reviewer", "decision_reason", "comment_eligible", "comment_text"],
           [[f.finding_id, f.gate, f.kind, f.scope_count, f.proposed_severity,
             f.decision or "", f.final_severity, f.reviewer, f.decision_reason,
             f.comment_eligible, f.comment_text] for f in findings])
    written += ["findings.json", "findings.csv"]

    confirmed = [f for f in findings if f.comment_eligible]
    if confirmed:
        write_comment_sheet(out / "comment_sheet_DRAFT.docx", confirmed, run, rev)
        written.append("comment_sheet_DRAFT.docx")
    return written


COLUMNS = ["No.", "Reference", "PECC2/Owner's Comments", "Rev.", "Com. by",
           "Supplier's response and clarification", "Com. Status", "App. Status"]


def write_comment_sheet(path: Path, confirmed: list[Finding], run: ReviewRun, rev: str) -> None:
    try:
        from docx import Document
    except ImportError as e:  # pragma: no cover
        raise RuntimeError("python-docx required: pip install -e .[report]") from e
    doc = Document()
    doc.add_heading("COMMENT SHEET - DRAFT (not issued)", level=1)
    doc.add_paragraph(f"Document: {run.document_name}   Revision: {rev}   "
                      f"Source: {run.source_mode} ({run.acquired_at})")
    doc.add_paragraph("Draft for BIM Manager review. Issuance and approval status "
                      "are assigned by BIM Manager/DC, not by this tool.")
    t = doc.add_table(rows=1, cols=len(COLUMNS))
    t.style = "Table Grid"
    for c, h in zip(t.rows[0].cells, COLUMNS):
        c.text = h
    for i, f in enumerate(confirmed, 1):
        cells = t.add_row().cells
        vals = [str(i), f"{f.gate} / {f.rule_id}", f.comment_text, rev, f.reviewer,
                "", "O", ""]  # supplier response and App. Status stay blank
        for c, v in zip(cells, vals):
            c.text = v
    doc.save(path)
