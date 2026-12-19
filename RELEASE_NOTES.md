# TraceMesh v0.1.0

The first self-hosted release candidate packages Kubernetes discovery, Prometheus and Jaeger integration, observed dependency topology, statistical anomaly detection, RCA ranking and incident management.

Install from source using Compose or the local Helm chart. See [Deployment](DEPLOYMENT.md) for configuration and upgrade guidance. Registry packages are unpublished until the authorized release workflow completes.

## Known limitations

The ARM64 API image currently fails the high-severity container scan gate. Browser acceptance is pending. Production HTTPS, PostgreSQL TLS, effective RBAC, baseline readiness and external notifications must be validated in the target environment. The API supports one monitoring replica. RCA depends on observed telemetry and may abstain. The experimental 30–60 second detection target has not been demonstrated. See [Evaluation](EVALUATION_REPORT.md) for sample sizes and results.
