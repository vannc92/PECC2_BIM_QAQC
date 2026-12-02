from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from .providers import SnapshotError, SnapshotProvider
from .rules import load_profile, run_rules


def _validate(a) -> int:
    try:
        s = SnapshotProvider(a.snapshot).load()
    except SnapshotError as e:
        print(f"INVALID: {e}", file=sys.stderr)
        return 2
    print(f"OK: {s.document_name}, {len(s.assets)} assets, mode={s.source_mode}")
    return 0


def _run(a) -> int:
    try:
        snap = SnapshotProvider(a.snapshot).load()
        prof = load_profile(a.profile)
        run = run_rules(snap, prof)
    except (SnapshotError, ValueError, OSError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = Path(a.out) / f"run_{stamp}"
    out.mkdir(parents=True, exist_ok=False)  # never overwrite
    (out / "run_manifest.json").write_text(
        json.dumps(dataclasses.asdict(run), indent=2, ensure_ascii=False, default=str),
        encoding="utf-8")
    for r in run.results:
        print(f"{r.gate} {r.rule_id:<10} {r.result.value:<10} {r.reason}")
    print(f"-> {out}")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="pecc2-qaqc")
    sub = p.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("validate_snapshot")
    v.add_argument("snapshot")
    v.set_defaults(fn=_validate)
    r = sub.add_parser("run")
    r.add_argument("snapshot")
    r.add_argument("profile")
    r.add_argument("--out", default="output")
    r.set_defaults(fn=_run)
    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
