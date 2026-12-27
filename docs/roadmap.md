# Roadmap

The main flow is built and run locally first, then deployed, then the AI features and the trained model are added. One feature per branch and PR. [spec.md](spec.md) is the source of truth for design; this file tracks order and status.

| # | Feature | Where | Status |
|---|---|---|---|
| 1 | Foundation | Local | Done |
| 2 | Catalog | Local | Done |
| 3 | Accounts and ratings | Local | Done |
| 4 | Recommender v1 | Local | Done |
| 5 | Deployment | AWS | Done |
| 6 | "Why you'll like it" | Local + AWS | Done |
| 7 | "What should I watch?" agent | Local + AWS | Done |
| 8 | Recommender v2 | Local + AWS | Done |
| 9 | Polish and rehearsal | AWS | In progress: rehearsal left |
| 10 | Own AWS account | AWS | In progress: the site has moved, two weeks of watching follow ([plan](plans/own-aws-move.md)) |

- **Local prototype:** done after 4. **Assignment's minimum bar:** met after 7.
- 1 to 5 run in order. 6 and 8 can run in parallel after 5; 7 needs 6. If time runs short, cut 8.

## Done means

**1. Foundation**
- One command starts the four services, Postgres with pgvector, and the UI shell.
- Every service has a health check, RFC 7807 errors, tests, and a committed OpenAPI contract.
- CI runs lint, tests and the UI build on every PR.

**2. Catalog**
- Screen designs for the main flow are agreed before UI work starts.
- Seeded movies can be browsed, searched, and opened on a movie page.
- The OMDB job runs as a local command, respects the daily limit, and resumes where it stopped.
- Tests cover TMDB and OMDB being down or incomplete.

**3. Accounts and ratings**
- Google sign-in works on localhost; tests use a fake verifier.
- Ratings and watchlist survive a restart. A rating is saved even when the recommender is down.
- "Haven't seen" answers are stored, so onboarding does not repeat them.

**4. Recommender v1**
- Adaptive onboarding, match % and "For you" work end to end in the UI.
- Embeddings are created through Bedrock once and stored; tests use a fake.

**5. Deployment**
- A merge to `main` reaches the site on its subdomain over HTTPS.
- The OMDB job runs as a scheduled Lambda.
- Stop/start and restoring an S3 backup have been tested. The local database is copied to EC2.

**6. "Why you'll like it"**
- Explanations are grounded in the user's ratings and the movie's text, cached, and traced in Langfuse.
- With Bedrock down, the list still works.

**7. "What should I watch?" agent**
- A request returns 3–5 picks with reasons, within the spec's time limit, traced in Langfuse.
- Tests check the tool calls for fixed prompts.

**8. Recommender v2**
- v1 and v2 are compared on a MovieLens holdout. v2 is used only if it beats v1. The API does not change.

**9. Polish and rehearsal**
- UI and error cases reviewed, main flow end-to-end test passes, spec matches the code, demo rehearsed on the deployed site.

**10. Own AWS account**
- The site runs all the time in its own account, at the same address, with all users and ratings.
- It costs at most $30 a month: daily AI limits, and a budget behind them.
- An email says when the site, its backups or the OMDB job fail. Restoring a backup is tested every month.
