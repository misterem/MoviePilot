# MoviePilot

Rate movies you've seen, get a personal match % on every movie, and ask for what to watch next.

- [Spec](docs/spec.md): the design
- [Roadmap](docs/roadmap.md): feature order and status
- [Contributing](CONTRIBUTING.md): how changes are made

## Run it
Needs Docker.

```bash
cp .env.example .env   # first time only, then set JWT_SECRET (see below)
docker compose up --build
```

Open http://localhost:8080. The **Status** page shows the four services. API docs: `http://localhost:8080/api/<service>/docs`, where `<service>` is `users-ratings`, `catalog`, `recommender` or `ai`.

`docker compose down` stops it and keeps the data; `docker compose down -v` also deletes the database.

## Sign in with Google
1. In the [Google Cloud console](https://console.developers.google.com/auth/clients), create a client of type **Web application**. Authorized JavaScript origins: `http://localhost`, `http://localhost:8080` and `http://localhost:5173` (for `npm run dev`). No redirect URI or client secret is needed.
2. Put its client ID in `.env` as `GOOGLE_CLIENT_ID`, and set `JWT_SECRET` and `INTERNAL_SECRET` to your own random values (`openssl rand -hex 32`).

Without a client ID the site still runs; sign-in is shown as unavailable.

## Fill the catalog
1. Put `TMDB_API_KEY` (the v3 key), `OMDB_API_KEY` and `ENRICHER_SECRET` in `.env`.
2. Download [MovieLens 32M](https://files.grouplens.org/datasets/movielens/ml-32m.zip) (239 MB, non-commercial use) to `data/ml-32m.zip`.
3. With the stack running:

```bash
docker compose run --rm seed            # movies from TMDB; run again to continue or refresh
docker compose run --rm omdb-enricher   # scores from OMDB, up to 980 a day; run again each day
```

## Turn on recommendations
The match % and "For you" need one embedding per movie, made once through Amazon Bedrock (Titan Text Embeddings V2, about $0.02 for 5,000 movies). Only this job uses AWS.

1. In the AWS console, open Amazon Bedrock in your region and check that **Titan Text Embeddings V2** is available (on older accounts, request it under **Model access**).
2. Create a profile in `~/.aws` that may call `bedrock:InvokeModel` on `arn:aws:bedrock:<region>::foundation-model/amazon.titan-embed-text-v2:0`, for example with `aws configure --profile moviepilot` or `aws configure sso`. Keys stay in `~/.aws`, never in `.env`.
3. Put `AWS_PROFILE` and `AWS_REGION` in `.env`.
4. With the stack running and the catalog filled:

```bash
docker compose run --rm embed   # run again after a new seed, or to continue after a stop
```

It skips movies whose text has not changed, so a run that stops (Bedrock throttled, credentials expired, Ctrl+C) continues where it stopped. Compose mounts `~/.aws` read-only into this job only.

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
| `jobs/omdb-enricher` | Gets scores from OMDB through catalog's API |
| `libs/common` | Setup shared by the services; no business logic |
| `contracts/openapi` | Committed API contracts, exported from the code |
| `web` | React UI and the Caddy config that serves it and the APIs |
| `infra/postgres` | Creates one role and schema per service on first start |
