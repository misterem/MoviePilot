# Plan: Foundation (roadmap feature 1)

**Goal:** `docker compose up --build` starts the whole skeleton with the compose setup later deployed to EC2, so each later feature only adds its own logic.

**Out:** business logic, Google sign-in, TMDB/OMDB calls, any AWS resource.

## Choices

| Choice | Chosen | Alternatives |
|---|---|---|
| Python and packages | Python 3.13, uv workspace (one lockfile, each service declares its own dependencies) | 3.14 (more risk of missing ML wheels); Poetry or pip (weaker workspaces, slower) |
| Layout | `services/{users-ratings,catalog,recommender,ai}`, `libs/common`, `web/`, `contracts/openapi/`; one `services/Dockerfile` with the service as a build argument | A Dockerfile per service (four near-identical copies) |
| Shared code | Small `libs/common`: app setup, RFC 7807 errors, health, settings, DB connection. No business logic or tables | Copy into each service (copies drift) |
| Migrations | Alembic per service, run when its container starts, version table in its own schema | Plain SQL files (we track versions); one shared Alembic (breaks service boundaries) |
| Browser access | Caddy at `http://localhost:8080` serves the React build and forwards `/api/<service>/*`; `npm run dev` proxies `/api` there | A port per service plus CORS (differs from deployment) |

- **Database:** a Postgres role per service that can access only its schema. Postgres is not published on the host.
- **Data access:** SQLAlchemy 2 + psycopg, synchronous.
- **Health:** `GET /health` queries the database: 200, or a 503 problem response.
- **Contracts:** one command exports them; tests fail if a committed file is stale, and schemathesis checks responses against it.
- **UI:** npm, Node 26, React Router. Plain layout, placeholder pages, four-service status panel. Visual design waits for feature 2.

## Steps
1. `libs/common`, tests first.
2. Four services: migrations, tests against real Postgres (testcontainers), contracts.
3. Compose, Postgres setup, Caddy, `.env.example`.
4. UI shell and a Vitest test.
5. GitHub Actions: ruff, Python tests, UI lint, test and build.
6. README, roadmap status, spec (within 4 pages).
7. Run it and test two failures: Postgres stopped (503 problem responses, then recovery) and one service stopped (the UI shows only that one down).
