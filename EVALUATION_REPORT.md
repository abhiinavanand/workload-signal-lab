# TraceMesh evaluation evidence

## Scope

This report adds the Milestone 9 offline regression checks to the existing experimental evidence. Results from different environments are kept separate. No new faults were injected.

## Original research

The read-only JavaScript/Python replay covered 36 complete trials with zero score or ordering mismatches. See [research parity](test-results/m9/research-parity.json). Parity does not establish performance on a new application.

## TraceMesh live experiments

The earlier CPU trials reported detection at 111.6 and 127.8 seconds. The Milestone 5 incident lifecycle evidence remains in [live validation](LIVE_VALIDATION.md). No new live fault latency was measured in Milestone 9.

## Interrupted Milestone 7

The partial report contains 29 attempts, 15 valid faults, 3 valid controls, 7 aborted attempts and 4 invalid attempts. Valid failed detections are retained. The same 15 valid single-fault trials are used for all five RCA algorithms.

| Algorithm | Top 1 | Top 3 | MRR | Abstention |
| --- | ---: | ---: | ---: | ---: |
| anomaly_only | 80.0% | 86.7% | 0.833 | 13.3% |
| anomaly_topology | 86.7% | 86.7% | 0.867 | 13.3% |
| anomaly_temporal | 80.0% | 86.7% | 0.833 | 13.3% |
| topology_aware | 86.7% | 86.7% | 0.867 | 13.3% |
| evidence_topology_aware | 80.0% | 80.0% | 0.800 | 20.0% |

The original workload-trial confusion matrix is TP 15, FP 7, FN 0, TN 32. Precision is 0.682, recall 1.000 and F1 0.811. The control false-positive rate is zero on three controls. Non-target affected workloads account for false positives in the workload-trial calculation. See the [partial report](test-results/m7/PARTIAL_REPORT.md) and [complete aggregates](test-results/m7/summary.json).

Milestone 9 replayed 3,400 archived rankings with zero mismatches using identical evidence. A persistence-only sensitivity check on the same recorded five-minute observations changed CPU persistence from three to two. Mean first target detection latency moved from 64.68 to 60.41 seconds, with unchanged aggregate confusion counts. This is exploratory reuse. It cannot establish the accuracy or latency of a 60-second rate window. No held-out validation of faster profiles is available. See [sensitivity](test-results/m9/accuracy-sensitivity.json) and [ranking parity](test-results/m9/recorded-ranking-parity.json).

## Independent OpenTelemetry Demo

The healthy validation verified four directed dependencies against 33 sampled traces and 11 historical metric values against Prometheus. No fault accuracy estimate is available for this application. Milestone 9 added supplemental gRPC queries and verified 15 available historical query values. See [independent validation](INDEPENDENT_APP_VALIDATION.md) and [query evidence](test-results/m9/extended-historical.json).

## Limitations

The original research, live demo trials, interrupted experiment matrix and independent healthy validation have different protocols and must not be pooled. Faster profiles require independent held-out trials and healthy controls. No new incident resolution or recovery latency estimate is supported. See [performance report](PERFORMANCE_REPORT.md) for collection timings and synthetic scaling.
