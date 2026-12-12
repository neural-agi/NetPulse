# NetPulse

NetPulse is a planned internet reliability measurement project. This repository now has a local development foundation: a FastAPI health-check service, PostgreSQL with an empty Alembic migration environment, and a Next.js dashboard shell. Telemetry collection, ingestion, authentication, and domain data are not implemented.

## Local development

Run Docker Desktop with Compose v2. The API image uses Python 3.13; the web image uses Node 22. Dependency declarations and lockfiles are in `apps/api/pyproject.toml` and `apps/api/requirements.lock` (runtime) and `apps/api/requirements-dev.lock` (development), and `apps/web/package.json` and `apps/web/package-lock.json`.

From the repository root, copy `.env.example` to `.env` (then replace the local placeholder password for non-disposable use), then start the stack:

```bash
cp .env.example .env
docker compose --env-file .env -f infra/local/compose.yaml up --build
```

Services are published on loopback only:

- Dashboard: http://127.0.0.1:3000
- API liveness: http://127.0.0.1:8000/api/v1/health/live
- API readiness (includes PostgreSQL): http://127.0.0.1:8000/api/v1/health/ready
- PostgreSQL: 127.0.0.1:5432

Stop services with `docker compose --env-file .env -f infra/local/compose.yaml down`. PostgreSQL data stays in the named `postgres-data` volume. Removing that data requires an explicit volume removal; do not use it as routine shutdown.

For backend development outside Docker, use Python 3.13, create a virtual environment in `apps/api`, run `uv pip sync requirements-dev.lock` followed by `uv pip install --no-deps -e .`, then run `python -m pytest` from that directory. For frontend development, use Node 22, run `npm ci`, then `npm run typecheck` or `npm run build` from `apps/web`.

## Current limitations

The API exposes only liveness and database readiness. Readiness returns 503 when PostgreSQL is unavailable without exposing connection details. The dashboard uses explicit unavailable placeholders; it does not display fabricated telemetry or metrics. The database has no telemetry/domain tables, and Alembic has no domain migrations. No cloud infrastructure or deployment is included.

See [PROJECT_BRIEF.md](PROJECT_BRIEF.md) for authoritative requirements, [AGENTS.md](AGENTS.md) for repository rules, and the [accepted telemetry ADRs](docs/adr/) for design decisions.
