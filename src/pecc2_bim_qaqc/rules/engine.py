from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

from ..models import PropState, ReviewRun, RuleResult, Snapshot, Status


def load_profile(path: str | Path) -> dict:
    p = json.loads(Path(path).read_text(encoding="utf-8"))
    for k in ("profile_id", "version", "rules"):
        if k not in p:
            raise ValueError(f"profile missing {k}")
    ids = [r["rule_id"] for r in p["rules"]]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate rule_id in profile")
    return p


def _resolve(asset, aliases):
    """First alias that is present wins; returns (alias, PropValue)."""
    best = None
    for a in aliases:
        pv = asset.get(a)
        if pv.state is not PropState.ABSENT:
            if pv.state is PropState.VALUE:
                return a, pv
            best = best or (a, pv)
    return best or (aliases[0], asset.get(aliases[0]))


def _required_props(rule, snap):
    fields = rule["fields"]
    applicable = len(snap.assets)
    failed_ids, unverified, checked = [], 0, 0
    for a in snap.assets:
        bad = False
        unk = False
        for f in fields:
            _, pv = _resolve(a, f["aliases"])
            if pv.state is PropState.ERROR:
                unk = True
            elif pv.state is not PropState.VALUE:
                bad = True
        if unk and not bad:
            unverified += 1
            continue
        checked += 1
        if bad:
            failed_ids.append(a.asset_id)
    return applicable, checked, failed_ids, unverified


def _unique_tag(rule, snap):
    counts = Counter()
    vals = {}
    unverified = 0
    for a in snap.assets:
        _, pv = _resolve(a, rule["aliases"])
        if pv.state is PropState.ERROR:
            unverified += 1
        elif pv.state is PropState.VALUE:
            v = pv.value.strip()
            counts[v] += 1
            vals.setdefault(v, []).append(a.asset_id)
    failed = [i for v, ids in vals.items() if counts[v] > 1 for i in ids]
    return len(snap.assets), sum(counts.values()), failed, unverified


def _units(rule, snap):
    if not snap.units:
        return 1, 0, [], 1  # unknown units -> UNVERIFIED
    ok = snap.units in rule["allowed"]
    return 1, 1, ([] if ok else ["document"]), 0


def _manifest(rule, snap):
    m = snap.meta.get("manifest") or {}
    expected = m.get("expected")
    if not expected:  # no reviewer-confirmed deliverable list -> cannot verify
        return 1, 0, [], 1
    submitted = set(m.get("submitted", []))
    failed = [f"missing:{e}" for e in expected if e not in submitted]
    exts = [e.lower() for e in rule.get("required_extensions", [])]
    have = {Path(x).suffix.lower() for x in submitted}
    failed += [f"missing_ext:{e}" for e in exts if e not in have]
    total = len(expected) + len(exts)
    return total, total, failed, 0


def _filename(rule, snap):
    pat = rule.get("pattern")
    if not pat or pat == "TBD":
        return 1, 0, [], 1
    ok = re.fullmatch(pat, snap.document_name) is not None
    return 1, 1, ([] if ok else [snap.document_name]), 0


def _forbidden_labels(rule, snap):
    pats = [re.compile(p) for p in rule["forbidden_patterns"]]
    failed = [a.asset_id for a in snap.assets if any(p.search(a.label) for p in pats)]
    return len(snap.assets), len(snap.assets), failed, 0


def _repeated_labels(rule, snap):
    groups = {}
    for a in snap.assets:
        if not a.label.strip():
            continue
        parent = a.tree_path.rsplit("/", 1)[0] if "/" in a.tree_path else ""
        groups.setdefault((parent, a.label.strip()), []).append(a.asset_id)
    failed = [i for ids in groups.values() if len(ids) > 1 for i in ids]
    return len(snap.assets), len(snap.assets), failed, 0


def _manual(rule, snap):
    return 1, 0, [], 1  # always needs a reviewer-supplied result


_CHECKS = {"required_props": _required_props, "unique_value": _unique_tag,
           "document_units": _units, "manifest_files": _manifest,
           "filename_pattern": _filename, "forbidden_labels": _forbidden_labels,
           "repeated_labels": _repeated_labels, "manual": _manual}


def run_rules(snap: Snapshot, profile: dict, manual: dict | None = None) -> ReviewRun:
    results, limits = [], []
    for rule in profile["rules"]:
        if not rule.get("enabled", True):
            continue
        if rule["check"] not in _CHECKS:
            raise ValueError(f"unknown check {rule['check']!r} in {rule['rule_id']}")
        applicable, checked, failed_ids, unverified = _CHECKS[rule["check"]](rule, snap)
        status = rule.get("requirement_status", "pending")
        if applicable == 0:
            res, reason = Status.NA, "no applicable assets in scope"
        elif checked == 0 and unverified:
            res = Status.UNVERIFIED
            reason = rule.get("unverified_reason", "data could not be read")
        elif failed_ids and status == "approved":
            res, reason = Status.FAIL, f"{len(failed_ids)} of {checked} failed"
        elif failed_ids:
            res = Status.UNVERIFIED
            reason = (f"{len(failed_ids)} of {checked} deviate, but basis is '{status}'; "
                      "reviewer must confirm before FAIL")
        elif unverified:
            res, reason = Status.UNVERIFIED, f"{unverified} item(s) unreadable"
        elif checked == 0:
            res, reason = Status.UNVERIFIED, "no readable values to check"
        else:
            res, reason = Status.PASS, f"{checked} checked"
        if rule["check"] == "manual":
            res, reason = _apply_manual(rule["rule_id"], (manual or {}), res, reason)
        results.append(RuleResult(rule["rule_id"], rule["gate"], rule["name"], res,
                                  applicable, checked, len(failed_ids), unverified,
                                  reason, status, sorted(failed_ids)))
    if not snap.complete:
        limits.append("snapshot incomplete")
    limits.append("G05/G06 require manual reviewer verification")
    if snap.source_mode != "live_mcp":
        limits.append("offline snapshot: not a live acquisition")
    return ReviewRun(snap.source_mode, snap.acquired_at, snap.document_name,
                     profile["profile_id"], profile["version"], results, limits)


def _apply_manual(rule_id, manual, res, reason):
    """Reviewer-supplied result for manual gates. Evidence is mandatory."""
    m = manual.get(rule_id)
    if not m:
        return res, reason
    result = m.get("result")
    if result not in {s.value for s in Status} or result == Status.UNVERIFIED.value:
        raise ValueError(f"{rule_id}: manual result must be PASS, FAIL or N/A")
    if result == Status.NA.value and not m.get("reason"):
        raise ValueError(f"{rule_id}: N/A requires an explanation")
    if result != Status.NA.value and not m.get("evidence"):
        raise ValueError(f"{rule_id}: {result} requires evidence reference")
    if not m.get("reviewer"):
        raise ValueError(f"{rule_id}: manual result requires reviewer")
    return Status(result), f"manual: {m.get('evidence') or m.get('reason')} ({m['reviewer']})"
