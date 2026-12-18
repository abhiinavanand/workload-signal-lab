# Validation evidence

- `pre-stop-container-state.json.txt` records the approved containers before stopping.
- `healthy-traffic.jsonl` records bounded traffic completion and pressure samples. `traffic-driver.py` is the exact local driver used. It writes to the same output path, so preserve the log before any rerun.
- `discovery-initial.json`, `topology-final.json`, `jaeger-traces-initial.json`, `jaeger-trace-summary.json` and `prometheus-targets.json` contain live discovery and tracing evidence.
- `prometheus-queries-initial.json` and `metric-comparison.json` contain direct Prometheus queries and matched TraceMesh values.
- `baseline-capture.json`, `anomalies-after-baseline.json` and `healthy-rca.json` contain healthy baseline and investigation results.
- `backend-tests.txt`, `frontend-tests.txt`, `frontend-lint.txt`, `frontend-build.txt` and `research-parity.json` record automated checks.
- Earlier `resource-check.txt` records the pre-approval contention. Final pressure, node and Metrics API snapshots are also included.

The approved CPU trial is recorded in `cpu-trial-live/`, with a failed pre-injection setup attempt in `cpu-trial/`. See the evaluation summary and [live report](../LIVE_VALIDATION.md). No other fault trials were run.
