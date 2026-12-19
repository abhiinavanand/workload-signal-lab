# Database migrations

Run migrations from the backend directory using the same `DATABASE_URL` as the API.

```sh
cd backend
../.venv/bin/alembic upgrade head
../.venv/bin/alembic current
```

Revision 005 adds monitoring configuration, incidents, observations, rankings and transitions. Revision 006 adds the latest cycle summary. Foreign keys cascade incident history deletion and indexes support incident lookup. Both revisions are additive and reversible.

For a disposable database, verify the reverse path with `alembic downgrade 004`, then `alembic upgrade head`. Downgrading removes incident history and monitoring configuration. Back up production data and review retention before any downgrade. Do not downgrade the shared database as a test.

An optional PostgreSQL integration test requires a migrated disposable database named `tracemesh_m5_check_*`. Set `TEST_DATABASE_URL` to its SQLAlchemy URL and run `pytest -q backend/tests` from the repository root. The test writes deterministic fixtures only to that disposable database.

Revision 007 adds baseline capture decisions and durable monitoring cycle records. Downgrading to 006 drops these two tables and their records. Test downgrade/upgrade only on a disposable database.
