from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from .providers import NavisExportProvider, SnapshotError, SnapshotProvider
from .reporting import export_all
from .review import build_findings, load_decisions
from .rules import load_profile, run_rules


def _validate(a) -> int:
    try:
        s = SnapshotProvider(a.snapshot).load()
    except SnapshotError as e:
        print(f"INVALID: {e}", file=sys.stderr)
        return 2
    print(f"OK: {s.document_name}, {len(s.assets)} assets, mode={s.source_mode}")
    return 0


def _load(a):
    if a.tree or a.props or a.manifest:
        if not (a.tree and a.props and a.manifest):
            raise SnapshotError("--tree, --props and --manifest are all required together")
        return NavisExportProvider(a.tree, a.props, a.manifest, group_paths=a.group_path,
                                   group_depth=a.group_depth,
                                   group_parents=a.group_parent).load()
    if not a.snapshot:
        raise SnapshotError("give a snapshot JSON or --tree/--props/--manifest")
    return SnapshotProvider(a.snapshot).load()


def _run(a) -> int:
    try:
        snap = _load(a)
        prof = load_profile(a.profile)
        dec = load_decisions(a.decisions) if a.decisions else {}
        run = run_rules(snap, prof, dec.get("manual"))
        findings = build_findings(run, prof, dec)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        out = Path(a.out) / f"run_{stamp}"
        written = export_all(run, findings, prof, out, rev=a.rev)
    except (SnapshotError, ValueError, OSError, RuntimeError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    for r in run.results:
        print(f"{r.gate} {r.rule_id:<14} {r.result.value:<10} {r.reason}")
    conf = sum(f.comment_eligible for f in findings)
    print(f"findings: {len(findings)}, confirmed for comment sheet: {conf}")
    print(f"-> {out}: {', '.join(written)}")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="pecc2-qaqc")
    sub = p.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("validate_snapshot")
    v.add_argument("snapshot")
    v.set_defaults(fn=_validate)
    r = sub.add_parser("run")
    r.add_argument("profile")
    r.add_argument("--snapshot", help="offline snapshot JSON")
    r.add_argument("--tree", help="export_tree CSV")
    r.add_argument("--props", help="export_tree props CSV")
    r.add_argument("--manifest", help="acquisition manifest JSON")
    r.add_argument("--group-depth", type=int, help="tree depth of asset groups (reviewer-confirmed)")
    r.add_argument("--group-parent", action="append",
                   help="select direct children of this path as asset groups (repeatable)")
    r.add_argument("--group-path", action="append", help="explicit asset group path (repeatable)")
    r.add_argument("--out", default="output")
    r.add_argument("--decisions", help="reviewer decisions JSON")
    r.add_argument("--rev", default="pending", help="document revision (controlled input)")
    r.set_defaults(fn=_run)
    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
