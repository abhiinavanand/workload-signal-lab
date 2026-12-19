# Contributing

Use Python 3.12, Node 22, Docker Compose v2 and Helm 3. Create a disposable PostgreSQL database for integration tests. Never run tests against a production database or an unapproved cluster.

```sh
python3.12 -m venv .venv
.venv/bin/pip install -e './backend[dev]'
cd backend
../.venv/bin/ruff check .
../.venv/bin/pytest -q
cd ../frontend
npm ci
npm run lint
npm test
npm run build
```

Set DATABASE_URL and TEST_DATABASE_URL to a disposable PostgreSQL database for the full integration suite. Apply Alembic migrations before tests. Validate chart changes with `helm lint charts/tracemesh` and `helm template`. Run `python3.12 tools/check_versions.py` from the repository root.

Keep research algorithms and artifacts intact. Add deterministic tests for changes and describe the evidence and limitations. Remove secrets, private addresses and personal details from reports. Do not run fault experiments or publish releases without approval. Review third-party licenses before adding dependencies.
