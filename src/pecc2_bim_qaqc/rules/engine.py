from __future__ import annotations

import json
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


_CHECKS = {"required_props": _required_props, "unique_value": _unique_tag,
           "document_units": _units}


def run_rules(snap: Snapshot, profile: dict) -> ReviewRun:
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
            res, reason = Status.UNVERIFIED, "data could not be read"
        elif failed_ids and status == "approved":
            res, reason = Status.FAIL, f"{len(failed_ids)} of {checked} failed"
        elif failed_ids:
            res = Status.UNVERIFIED
            reason = (f"{len(failed_ids)} of {checked} deviate, but basis is '{status}'; "
                      "reviewer must confirm before FAIL")
        elif unverified:
            res, reason = Status.UNVERIFIED, f"{unverified} item(s) unreadable"
        else:
            res, reason = Status.PASS, f"{checked} checked"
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
