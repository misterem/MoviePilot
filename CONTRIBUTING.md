# Contributing

## Workflow
1. Branch from an up-to-date `main`: `feat/<name>`, `fix/<name>` or `docs/<name>`. Never commit directly to `main`.
2. Write a short plan for the feature and agree on it before coding.
3. Build in small commits, tests first where practical.
4. Run the feature locally, including at least one failure case.
5. Open a PR. Merge only after review and green CI.
6. In the same PR, update [docs/spec.md](docs/spec.md) if the design changed, and the status in [docs/roadmap.md](docs/roadmap.md).

Keep PRs small enough to review in one sitting; split the feature if needed.

## Rules
- **Service boundaries:** a service reads only its own schema. Everything else goes through HTTP.
- **Contracts:** an API change updates `contracts/openapi/<service>.json` in the same PR.
- **Errors:** RFC 7807 `application/problem+json` with a stable `type`. Set timeouts on calls to other services and define what happens when they fail.
- **Tests:** external services (TMDB, OMDB, Google, Bedrock, S3) are mocked. CI needs no real keys.
- **Secrets:** local `.env` or SSM Parameter Store, never in the repo. List variable names in `.env.example`.
- **Data:** datasets and model files are not committed.
- **Spec length:** `docs/spec.md` stays within 4 pages. When adding, cut something.
