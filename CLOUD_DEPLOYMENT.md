# Single-VPS K3s deployment guide

An initial demonstration recommendation is Linux with 4 vCPUs, 8 GB RAM and 80 GB SSD. These are planning estimates, not benchmark-validated minimums. Size PostgreSQL and telemetry retention separately. This guide does not provision infrastructure.

## Prepare the host

Use a supported Linux distribution, install security updates, create a non-root operator with sudo, and require SSH keys. Disable password and root SSH login after verifying a second key-based session. Restrict SSH to your management IP. Configure a host firewall and provider firewall to allow only SSH from that IP and public TCP 80/443 for HTTPS ingress. Keep TCP 6443, PostgreSQL, Prometheus, Jaeger and node ports private. K3s networking also needs its documented internal host rules.

Install K3s and Helm using their official instructions. Review the installers before running them. For a single-node demonstration, install K3s with Traefik or an equivalent ingress controller. The [K3s quick start](https://docs.k3s.io/quick-start) and [Helm 3 installation guide](https://helm.sh/docs/v3/intro/install/) provide alternatives and verification guidance.

```sh
curl -fsSL https://get.k3s.io -o install-k3s.sh
# Review the script and select a supported K3s version before execution.
: "${K3S_VERSION:?Set the approved K3s version}"
sudo env INSTALL_K3S_VERSION="$K3S_VERSION" sh install-k3s.sh
curl -fsSL https://raw.githubusercontent.com/helm/helm/main/scripts/get-helm-3 -o install-helm.sh
# Review the script before execution.
chmod 700 install-helm.sh
./install-helm.sh
sudo k3s kubectl get nodes
helm version
```

Store the kubeconfig with mode 600 and use an authenticated local tunnel for administration.

## DNS and TLS

Point a DNS A or AAAA record at the VPS. Configure the ingress controller with a valid certificate from your certificate manager or provision a TLS Secret securely. Set the hostname, TLS Secret, trusted proxy CIDRs and secure cookies in the [example values](examples/helm/values.yaml). Only expose the authenticated TraceMesh dashboard over HTTPS. Test certificate renewal and redirect HTTP to HTTPS. Do not expose the Kubernetes API or telemetry services publicly.

## Install

Configure a persistent PostgreSQL service with TLS and backups. Create the database and session Secrets following [DEPLOYMENT.md](DEPLOYMENT.md). For a private demonstration, the chart's bundled PostgreSQL can use the K3s storage class with `postgresql.enabled: true`. It requires a password Secret and an appropriately secured connection; production mode requires verified PostgreSQL TLS, which the bundled demo server does not configure.

Provide private Prometheus and Jaeger endpoints and matching allowlists. Configure standard Kubernetes/cAdvisor and application scrapes in Prometheus and OTLP export to Jaeger. Verify workload identity attributes and baseline readiness in the dashboard. Install with the local chart until packages have been approved and published.

```sh
kubectl --context "$CONTEXT" get nodes
helm --kube-context "$CONTEXT" upgrade --install tracemesh charts/tracemesh --namespace tracemesh --create-namespace -f values.yaml --wait
kubectl --context "$CONTEXT" -n tracemesh get pods,ingress,pvc
```

## Operate

Monitor pod readiness, disk space, database capacity, monitoring cycle age and integration health. Keep encrypted, off-host PostgreSQL backups and test restoration into a new database. Use `pg_dump` with a protected password file and verified TLS. Inspect sanitized API logs and Kubernetes events for failed probes. Check network policies, DNS, certificate names and ServiceAccount permissions when integrations fail.

Before upgrades, take and verify a backup. Use Helm history and rollback as described in DEPLOYMENT.md. Helm rollback does not revert migrations. Preserve PVCs and Secrets during uninstall. Test HTTPS, login, RBAC, notifications and baseline recovery in the actual environment before declaring production acceptance.
