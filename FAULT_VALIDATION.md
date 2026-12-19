# Milestone 7 experimental validation

## Scope and safety

The approved environment is `kind-tracemesh-test`, namespace `demo-app`. The runner verifies the dedicated kubeconfig, kind container identity, stopped original containers, API readiness, node readiness, VM pressure, application selectors, telemetry, baseline readiness and incident state before injecting. It uses exact pod selectors and unique ownership labels. A separate watchdog removes only owned resources on an expired deadline, pressure failure or recorder exit. Namespace injection annotation is restored when the runner added it.

The application is the existing Gateway → Orders → Payments chain. Traffic is limited to one GET per second. Ground truth and trial metadata stay in the external recorder and are never passed to TraceMesh. Automatic monitoring runs on an isolated copy of the local database. Its opt-in evidence capture records the inputs used by the monitoring cycle without changing RCA scoring.

## Protocol

Run only with explicit approval and the dedicated local services running.

```sh
.venv/bin/python tools/experimental_validation.py --execute-approved
.venv/bin/python tools/evaluate_experiments.py
.venv/bin/python tools/verify_prometheus_evidence.py
```

The runner refuses existing chaos resources and an armed or stop marker. Completed trial IDs are skipped on resume. An interrupted trial requires inspection and cleanup before any manual decision to retry. Never remove a stop marker until the cause has been investigated. Verify the original containers remain stopped.

| Scenario | Configuration | Planned repetitions |
| --- | --- | --- |
| A | CPU, one worker, 50%, 120 s | 3 |
| B | Memory, 32 MiB, 120 s, requires 24 MiB additional measured reserve | 3 |
| C | Egress to downstream pod, 500 ms delay, 120 s | 3 |
| D | Pod failure, 60 s | 3 |
| E | Egress to downstream pod, 20% loss, 120 s | 3 |
| F | HTTP 500 on requests carrying a validation header, approximately 30% of gateway requests, 120 s | 3 |
| G | Distinct workloads, CPU 90 s and memory 120 s | 3 |
| H | No fault, 120 s bounded traffic | 6 |

Recovery requires at least 300 seconds of observation and three distinct healthy monitoring cycles, with a 720-second timeout. The five-minute Prometheus rate window can retain fault effects after removal. The runner stops on interrupted monitoring, failed cleanup, unavailable infrastructure scrapes or severe VM pressure.

## Evaluation rules

The raw runner classification is retained. The offline evaluator can additionally invalidate a trial for missing required telemetry. A fault requires Chaos Mesh injection confirmation and independent evidence of the intended effect. CPU and memory require measured increases, network trials require observed traffic impact or direct kernel netem evidence, pod failure requires readiness loss, and HTTP requires observed eligible 500 responses. These checks establish validity independently of detector or RCA performance. Missing telemetry is excluded from healthy controls.

All five methods replay identical captured observations and verified edges. The default replay is compared with the recorded automatic ranking. Single-fault Top-1 and Top-3 use the first localized candidate ranking within the trial and recovery window. MRR uses the first rank of the true workload, with zero for abstention or absence. Multi-fault precision, recall, F1 and exact-set identification use the first localized suspected-root set. A merged incident is a review candidate, since propagation can justify grouping. Scores are heuristic scores.

Anomaly confusion counts use one workload per valid trial, with directly faulted workloads as positives. Propagated symptoms may count as false positives under this direct-fault definition. Missing relevant evidence is excluded. Healthy-control false-positive rate uses only control workload-trials. Timing uses observed timestamps, including injection confirmation and cleanup confirmation as bounds where exact onset or removal is unknown. Recorder gaps and monitoring-cycle failures are reported separately.

## Evidence

[Results](test-results/m7/) contain configuration, per-trial operations, raw Prometheus and monitoring samples, Chaos Mesh status, incident histories, SSE events, independent impact checks, captured monitoring inputs, offline rankings, aggregate CSV and charts. [Live validation](LIVE_VALIDATION.md) records the observed outcome and limitations.

## Observed infrastructure corrections

The initial pod-selector network experiments reported injection but produced no sustained latency increase. The application connects to Service IPs before kube-proxy translation. The corrected manifest targets only the verified private ClusterIP of the selected demo Service using Chaos Mesh's [IPv4 target filter](https://chaos-mesh.org/docs/simulate-network-chaos-on-kubernetes/). Kernel qdisc evidence and traffic measurements confirm the corrected delay. Initial invalid attempts remain in the results.

Packet loss is verified from the selected pod's netem configuration and dropped-packet counters. TCP retransmission can mask the effect in median HTTP latency. The evaluator preserves the runner's classification and separately accepts completed trials with direct kernel drop evidence. This correction is independent of anomaly and RCA performance.

A host idle-sleep interval interrupted B3 monitoring. The watchdog removed the fault and the trial was repeated after healthy recovery. A temporary idle-sleep assertion was used while the runner was active. A pod-failure trial also terminated the original local gateway port-forward; the runner now owns and reconnects its forward. Neither interruption is treated as a successful trial.
