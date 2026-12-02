# MoviePilot

Rate movies you've seen, get a personal match % on every movie, and ask for what to watch next.

- [Spec](docs/spec.md): the design
- [Roadmap](docs/roadmap.md): feature order and status
- [Contributing](CONTRIBUTING.md): how changes are made

## Run it
Needs Docker.

```bash
cp .env.example .env   # first time only
docker compose up --build
```

Open http://localhost:8080. The **Status** page shows the four services. API docs: `http://localhost:8080/api/<service>/docs`, where `<service>` is `users-ratings`, `catalog`, `recommender` or `ai`.

`docker compose down` stops it and keeps the data; `docker compose down -v` also deletes the database.

## Develop
Needs [uv](https://docs.astral.sh/uv/) and Node 26. Docker must be running for the Python tests.

```bash
uv sync --all-packages
uv run pytest
uv run ruff check . && uv run ruff format --check .
uv run scripts/export_contracts.py   # after an API change
scripts/new_migration.sh catalog "add movies"   # after a model change; review the file
```

```bash
cd web
npm ci
npm run dev    # hot reload; API calls go to the running compose stack
npm run lint && npm test && npm run build
```

## Layout
| Path | What |
|---|---|
| `services/<name>` | One FastAPI service: code, tests and migrations |
| `libs/common` | Setup shared by the services; no business logic |
| `contracts/openapi` | Committed API contracts, exported from the code |
| `web` | React UI and the Caddy config that serves it and the APIs |
| `infra/postgres` | Creates one role and schema per service on first start |
