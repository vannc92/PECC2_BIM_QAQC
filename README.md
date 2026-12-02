# PECC2_BIM_QAQC

Python QA/QC engine for vendor Navisworks model extracts (O Mon IV). Rule core is
independent of the data source: `SnapshotProvider` (offline, labeled) and, later,
`LiveMcpProvider` (existing Navis MCP, read-only).

Status model: PASS / FAIL / UNVERIFIED / N/A. UNVERIFIED is never promoted to PASS.
No model data or real project files belong in this repository.

    pip install -e .[dev]
    pytest
    pecc2-qaqc validate_snapshot tests/fixtures/snapshot_ok.json
    pecc2-qaqc run tests/fixtures/snapshot_ok.json config/profiles/om4-working.json --out output
