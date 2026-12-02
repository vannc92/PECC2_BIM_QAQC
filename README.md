# PECC2_BIM_QAQC

Python QA/QC engine for vendor Navisworks model extracts (O Mon IV). Rule core is
independent of the data source: `SnapshotProvider` (offline, labeled) and, later,
`LiveMcpProvider` (existing Navis MCP, read-only).

Status model: PASS / FAIL / UNVERIFIED / N/A. UNVERIFIED is never promoted to PASS.
No model data or real project files belong in this repository.

    pip install -e .[dev]
    pytest
    pecc2-qaqc validate_snapshot tests/fixtures/snapshot_ok.json
    pecc2-qaqc run config/profiles/om4-working.json --snapshot tests/fixtures/snapshot_ok.json --out output
    pecc2-qaqc run config/profiles/om4-working.json --tree T.csv --props P.csv --manifest M.json --group-depth 1 --out output

## Reviewer decisions

`--decisions d.json` supplies reviewer input (never auto-generated):

    {"findings": {"F-G07-ID5": {"decision": "confirm|clarify|omit", "reviewer": "...",
                                "reason": "...", "severity": "Major"}},
     "manual":   {"G05-MANUAL": {"result": "PASS|FAIL|N/A", "evidence": "GA-101", "reviewer": "..."}}}

Only `confirm`ed findings reach `comment_sheet_DRAFT.docx` (Com. Status `O`, supplier response and
App. Status blank). Omit/clarify need a reason; severity changes need a reason; manual PASS/FAIL need
evidence, N/A needs an explanation.
