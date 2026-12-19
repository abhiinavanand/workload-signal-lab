# v0.1.0 release checklist

- [x] Versioned source, Dockerfiles, lockfiles and Helm chart prepared
- [x] Local Compose and isolated Helm installation checks recorded
- [x] Backend and frontend tests, lint, builds and migrations checked
- [x] Research replay compared with the original JavaScript implementation
- [x] Dependency audits run
- [x] Read-only scoped Kubernetes permissions checked
- [x] Rollback and retained storage checked
- [ ] Complete browser acceptance and responsive verification
- [ ] Verify production HTTPS, trusted proxy headers and PostgreSQL TLS
- [ ] Validate effective cluster-wide RBAC in the intended deployment
- [ ] Verify fresh baselines and external notification delivery
- [ ] Review all historical artifacts and repository visibility before publishing
- [x] Run container vulnerability scans and review findings
- [ ] Clear the ARM64 API high-severity container findings
- [ ] Obtain approval for publishing and deployment
- [ ] Configure the GitHub release environment with required reviewers and branch restrictions
- [ ] Run authorized release workflow and verify immutable packages

See [Installation validation](INSTALLATION_VALIDATION.md) for evidence and outstanding checks. No release workflow has been triggered.
