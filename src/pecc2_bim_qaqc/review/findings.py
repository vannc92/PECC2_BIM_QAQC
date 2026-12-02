"""G08: group results into findings and apply reviewer decisions.

The software never issues comments: only findings a reviewer has confirmed
are eligible for the draft Comment Sheet.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from ..models import ReviewRun, Status

DECISIONS = {"confirm", "clarify", "omit"}
SEVERITIES = {"Critical/Blocking", "Major", "Minor", "Observation"}


@dataclass
class Finding:
    finding_id: str
    rule_id: str
    gate: str
    kind: str  # discrepancy (proven) | basis_question (requirement not approved)
    scope_count: int
    affected_ids: list[str]
    evidence_summary: str
    proposed_severity: str
    comment_text: str
    decision: str | None = None
    decision_reason: str = ""
    reviewer: str = ""
    final_severity: str = ""
    comment_eligible: bool = False
    extra: dict = field(default_factory=dict)


def load_decisions(path: str | Path) -> dict:
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    d.setdefault("findings", {})
    d.setdefault("manual", {})
    return d


def build_findings(run: ReviewRun, profile: dict, decisions: dict | None = None) -> list[Finding]:
    rules = {r["rule_id"]: r for r in profile["rules"]}
    decisions = decisions or {}
    fd = decisions.get("findings", {})
    out: list[Finding] = []
    for r in run.results:
        deviating = bool(r.failed_ids) or r.result is Status.FAIL
        if not deviating:
            continue
        rule = rules[r.rule_id]
        ids = r.failed_ids
        n = len(ids) or 1
        kind = "discrepancy" if r.result is Status.FAIL else "basis_question"
        tmpl = rule.get("comment_template",
                        "{name}: {count} item(s) deviate from the requirement. Please review and correct.")
        f = Finding(
            finding_id=f"F-{r.rule_id}", rule_id=r.rule_id, gate=r.gate, kind=kind,
            scope_count=n, affected_ids=ids,
            evidence_summary=f"{r.reason}; basis status '{r.requirement_status}'",
            proposed_severity=rule.get("severity_suggestion", "Minor"),
            comment_text=tmpl.format(name=r.name, count=n),
        )
        d = fd.get(f.finding_id)
        if d:
            _apply(f, d)
        out.append(f)
    unknown = set(fd) - {f.finding_id for f in out}
    if unknown:
        raise ValueError(f"decisions reference unknown findings: {sorted(unknown)}")
    return out


def _apply(f: Finding, d: dict) -> None:
    dec = d.get("decision")
    if dec not in DECISIONS:
        raise ValueError(f"{f.finding_id}: decision must be one of {sorted(DECISIONS)}")
    if not d.get("reviewer"):
        raise ValueError(f"{f.finding_id}: reviewer required")
    if dec in {"omit", "clarify"} and not d.get("reason"):
        raise ValueError(f"{f.finding_id}: '{dec}' requires a reason")
    sev = d.get("severity", f.proposed_severity)
    if sev not in SEVERITIES:
        raise ValueError(f"{f.finding_id}: invalid severity {sev!r}")
    if sev != f.proposed_severity and not d.get("reason"):
        raise ValueError(f"{f.finding_id}: severity change requires a reason")
    f.decision, f.reviewer = dec, d["reviewer"]
    f.decision_reason, f.final_severity = d.get("reason", ""), sev
    if d.get("comment_text"):
        f.comment_text = d["comment_text"]
    f.comment_eligible = dec == "confirm"
