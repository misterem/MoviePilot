# MoviePilot — spec

## 1. Business
- **Product:** a taste.io-style movie recommender. Users rate movies they've seen and get a personal **match %** on every movie, plus recommendations.
- **Users:** casual movie watchers who waste time scrolling streaming catalogs and don't trust generic "top rated" lists.
- **Pain:** aggregate scores (IMDb, RT) describe the average viewer, not *you*. MoviePilot predicts how much **you** will like a movie and says why.

## 2. Solution and scope
- Google sign-in, rate movies 1–5, watchlist
- Personal match % and a "For you" list
- "Why you'll like it" explanation per movie (RAG)
- "What should I watch?" natural-language agent
- Movie data from TMDB + IMDb/Metacritic from OMDB

## 3. User flow
1. **Sign in with Google:** users-ratings verifies Google's ID token, creates the user on first login, and issues our own JWT in an HttpOnly cookie (7 days; sign-out deletes it). Every service gets the cookie on the one origin and can check the JWT with the shared `JWT_SECRET`.
2. **Onboarding (adaptive):** start with a few well-known movies. After each answer, the next movies to rate come from the recommender, chosen using what you've answered so far (likely seen, and informative about your taste), not at random: among the 1,000 most popular movies not yet answered, each pick is well known but unlike the movies already answered or picked. Options per movie: 1–5 ★, "haven't seen", "want to watch". Recommendations unlock at 10 ratings. The same "rate more" feed stays available afterwards. Served by `GET /recommendations/{user}/to-rate`.
3. **For you:** ranked list with match %, IMDb/Metacritic scores; expand → *Why you'll like it*. A toggle picks the method behind the list and its match % (predicted rating by default, or similarity); the browser remembers it, and the movie page follows it.
4. **Movie page:** details + scores + match % + rate it. A new rating is saved → the profile is recomputed → the list refreshes.
5. **Ask bar:** "something like Arrival but lighter, under 2h" → agent → 3–5 picks with reasons.

```mermaid
sequenceDiagram
  actor U as User
  participant W as Web UI
  participant R as users-ratings
  participant Rec as recommender
  participant C as catalog
  participant AI as ai
  Note over U,AI: 1. Sign in and onboarding (adaptive)
  U->>W: sign in with Google
  W->>R: POST /auth/google (ID token)
  R-->>W: our JWT (HttpOnly cookie)
  loop until 10 ratings (also the "rate more" feed later)
    W->>Rec: GET /recommendations/{user}/to-rate
    Rec-->>W: next movies to rate
    U->>W: rate, haven't seen, or want to watch
    W->>R: PUT /me/ratings/{movie} (or /me/not-seen, /me/watchlist)
    R->>R: save rating
    R->>Rec: POST /profiles/{user}/recompute (all ratings)
    R-->>W: saved, even if recompute fails
  end
  Note over U,AI: 2. For you
  U->>W: open "For you"
  W->>Rec: GET /recommendations/{user}
  Rec-->>W: ranked list + match %
  U->>W: expand a card
  W->>AI: GET /explanations/{user}/{movie}
  AI-->>W: "Why you'll like it" (RAG)
  Note over U,AI: 3. Ask the agent
  U->>W: "like Arrival, but lighter"
  W->>AI: POST /agent/ask
  AI->>C: search_movies
  AI->>Rec: get_recommendations(filters)
  AI->>AI: explain_match (RAG)
  AI-->>W: 3–5 picks with reasons
```

## 4. Service architecture
```mermaid
flowchart LR
  UI[React UI] --> USR[users-ratings]
  UI --> CAT[catalog]
  UI --> REC[recommender]
  UI --> AI[ai]
  USR -- recompute profile --> REC
  USR --> GOO[(Google sign-in)]
  REC --> CAT
  REC --> USR
  AI --> REC
  AI --> CAT
  AI --> USR
  CAT -- seed command --> TMDB[(TMDB API)]
  LMB[Lambda omdb-enricher] --> CAT
  LMB --> OMDB[(OMDB API)]
  AI --> BR[(Bedrock: Claude + Titan)]
  REC -- embed job --> BR
```
| Service | Responsibility | Owns |
|---|---|---|
| **users-ratings** | Google sign-in, our JWT, ratings, watchlist, "haven't seen" answers; asks the recommender to recompute after each rating | `users`, `ratings`, `watchlist`, `not_seen` |
| **catalog** | Movie search/details from its own tables; a seed command fetches and refreshes TMDB data; hands out OMDB calls within the daily limit and stores the scores | `movies`, `omdb_usage`, `movie_chunks`; TMDB client |
| **recommender** | Movie embeddings (embed job), taste profile, match %, ranked recommendations and the rate feed. **One API for every method and model version** | `movie_vectors`, `taste_profiles`, `recommendations`; model artifact in S3 |
| **ai** | LangGraph agent (`/agent/ask`) and RAG explanations (`/explanations`); Langfuse tracing | `explanations` cache; Bedrock client |

Rules: one Postgres (a container on EC2) with **a schema per service**. A service never reads another's schema; it uses HTTP. Each service has its own Postgres role that can access only its schema, and its own Alembic migrations, run at startup. Each service publishes `contracts/openapi/<service>.json`. `libs/common` holds shared setup only (errors, health, settings, DB connection). The browser uses one origin: Caddy serves the UI and forwards `/api/<service>/*`. Because Caddy forwards every path, calls between services and from jobs carry a shared secret (`INTERNAL_SECRET`, `ENRICHER_SECRET`), and a user's own data is only under `/me`, taken from the session cookie.

**Recommender versions (a new one is a new `?method=` value; existing calls do not change):**
- **v1 content-based:** one embedding per movie (Titan Text Embeddings V2, 1,024 numbers, from year, genres, director, the first 5 cast members and the overview; the title is left out because Titan matches on its words), made once by the embed job (`docker compose run --rm embed`), which reads movies from catalog's API and skips movies whose text has not changed. Vectors are centered (the catalog mean subtracted). Profile = Σ (stars − 3) × vector / Σ |stars − 3|. Two methods, each with its own list and match %, chosen with `?method=`:
  - **predicted** (default): predicted stars scaled to 1–99 (5 ★ → 99, 3 ★ → 50): the stars of the 10 rated movies most like it, averaged by similarity and pulled towards the user's average when they are only a little alike; a rated movie is predicted from the others. Sorted by predicted stars, then by similarity to the profile.
  - **similarity**: the movie's rank in the catalog by cosine similarity to the profile, scaled to 1–99 (90 % = more alike than about 90 % of the catalog). Sorted by that similarity.

  Known limit of predicted: a user whose ratings are all the same (e.g. all 5 ★) gets that rating, so the same %, for every movie; similarity still ranks them.

  Recomputed on every rating change, storing both methods' match for every movie. A method with no stored list answers 503 `profile_not_ready`, not an empty list. Lists missing a method (stored before it existed) are rebuilt when the recommender starts. v2 adds a third method.
- **v2 collaborative:** matrix factorization trained offline on **MovieLens 32M** (has TMDB IDs). A new user is folded in from their ratings → predicted stars → match %.

**AI features:**
- **Why you'll like it (RAG):** retrieve the user's top-rated movies nearest to the target (pgvector, through the recommender's API, which holds the movie vectors), plus the target's plot/review chunks, into Claude → 2-sentence reason. Cached per (user, movie, profile version).
- **What should I watch? (LangGraph agent):** parse the request into constraints → tools `search_movies`, `get_taste_profile`, `get_recommendations(filters)`, `explain_match` → 3–5 picks. Later: the same tools exposed via **MCP**.

## 5. Requirements
| # | Functional |
|---|---|
| FR1 | Sign in with Google; the account is created on first login |
| FR2 | Search movies (ignores accents and punctuation); view details with TMDB, IMDb and Metacritic scores |
| FR3 | Rate 1–5, change/remove a rating, add to watchlist |
| FR3b | "Rate more" feed suggests movies to rate based on the user's ratings so far |
| FR4 | After ≥ 10 ratings, show "For you" with match % per movie, and match % on any movie page |
| FR5 | "Why you'll like it" explanation for a recommended movie |
| FR6 | Natural-language ask → 3–5 picks with reasons |

| # | Non-functional |
|---|---|
| NFR1 | Errors use RFC 7807 `application/problem+json` with a stable `type` code |
| NFR2 | Degrade, don't fail: TMDB down → no effect, the site reads only stored data; OMDB missing → scores shown as "—"; Bedrock down → list still shown, no explanation; < 10 ratings → `409 need_more_ratings`; no embedding for any rated movie → `503 profile_not_ready` |
| NFR3 | `GET /recommendations` p95 < 500 ms (precomputed); agent answer < 15 s |
| NFR4 | OMDB ≤ 1,000 calls per UTC day: runs reserve calls in catalog before making them, 980 a day (20 are kept for a run that crosses midnight). TMDB data stored, refreshed by re-running the seed |
| NFR5 | Every LLM call traced in Langfuse (prompt, output, latency, cost) |
| NFR6 | Secrets in SSM Parameter Store; no keys in the repo |
| NFR7 | A rating is saved even if the recompute call fails (2 s timeout); the next recompute uses all ratings |
| NFR8 | Data survives EC2 stop or termination (separate EBS volume). `pg_dump` to S3 at boot, before deploys and every 2 h: losing the disk costs at most ~2 h of running time |
| NFR9 | After a start, every service comes back without manual steps. **Known limit:** the AWS account stops EC2 several times a day, so the site is down until it is started again |

## 6. Data model
```mermaid
erDiagram
  USER ||--o{ RATING : gives
  USER ||--o{ WATCHLIST : saves
  USER ||--o{ NOT_SEEN : "haven't seen"
  MOVIE ||--o{ RATING : receives
  MOVIE ||--o{ MOVIE_CHUNK : "plot/review text"
  MOVIE ||--o| MOVIE_VECTOR : "embedding"
  USER ||--|| TASTE_PROFILE : has
  USER ||--o{ RECOMMENDATION : gets
```
| Entity | Key fields |
|---|---|
| user | id, google_sub (unique), email, name, created_at |
| movie | tmdb_id (PK), imdb_id, title, year, runtime, genres[], director, cast[], overview, poster_path, search_text, tmdb_score, tmdb_votes, tmdb_fetched_at, imdb_rating, metacritic, omdb_attempted_at, omdb_fetched_at |
| movie_vector | tmdb_id (PK), popularity_rank, text_hash, embedding vector, centered vector, embedded_at. Owned by the recommender |
| omdb_usage | day (PK), calls |
| rating | user_id, tmdb_id, stars (1–5), updated_at — PK (user_id, tmdb_id). Saving one clears the movie from `not_seen` and `watchlist` |
| watchlist | user_id, tmdb_id, added_at — PK (user_id, tmdb_id) |
| not_seen | user_id, tmdb_id, answered_at — PK (user_id, tmdb_id). "Haven't seen" answers, so the rate feed does not ask again; refused for a rated movie |
| movie_chunk | id, tmdb_id, kind (plot/review), text, embedding vector |
| taste_profile | user_id, ratings (all, as last sent), rating_count, ratings_as_of (when users-ratings read them; an older recompute is ignored), vector, version, updated_at |
| recommendation | user_id, method, tmdb_id, match_pct, rank (1 = best in that method's list; the list is sorted by it), model_version, computed_at. One row per movie and method, rated ones included, so any movie page has a match |

Catalog seed: the ~5,000 movies with the most TMDB votes that are also in MovieLens 32M (ends October 2023). OMDB scores fill in over ≥ 6 days; runs missed while EC2 is off resume later.

## 7. Cloud architecture
```mermaid
flowchart TB
  B[Browser] -- "HTTPS, our subdomain" --> CD
  GH[GitHub Actions] -- push images --> ECR[(ECR)]
  GH -- "deploy via SSM, if running" --> EC2
  subgraph AWS
    subgraph EC2[EC2 + Elastic IP, docker compose]
      CD[Caddy + React build]
      S1[users-ratings]
      S2[catalog]
      S3s[recommender]
      S4[ai]
      PG[(Postgres + pgvector)]
    end
    EBS[(EBS data volume)]
    EB[EventBridge hourly] --> L[Lambda omdb-enricher]
    S3b[(S3: backups, models, MovieLens)]
    BR[Bedrock]
    SSM[SSM Parameter Store]
    CW[CloudWatch logs]
  end
  PG --> EBS
  ECR -- pull on boot --> EC2
  EC2 --> S3b & BR & SSM & CW
  L --> CD
  S4 --> LF[Langfuse Cloud]
```
- **Domain:** a subdomain we own points (A record) to the Elastic IP. Caddy gets and renews the HTTPS certificate; certificates are kept on the data volume.
- **Boot:** mount the volume, pull the latest images from ECR, start docker compose. If the pull fails, start the images already on disk.
- **Access:** EC2 uses an IAM instance role (no static keys). The Lambda calls catalog over HTTPS with a shared secret.

## 8. Test plan
| Level | What | Tools |
|---|---|---|
| Unit | Profile math, match % scaling, error mapping, agent nodes | pytest |
| Service | Each API against a real Postgres; TMDB/OMDB/Google mocked; rating saved when the recommender is down | pytest + testcontainers, httpx mock transport |
| AWS mocks | S3 model load and backup upload | moto |
| Recovery | Stop/start EC2 and restore an S3 backup into an empty database, checked before demo day | manual checklist |
| LLM | Bedrock stubbed with a fake LLM; assert the agent calls the right tools for fixed prompts | LangChain fake chat model |
| Contract | Responses match `contracts/openapi/*.json` | schemathesis |
| Model quality | v1 vs v2 on a MovieLens holdout (RMSE, precision@10) | offline script |
| UI | Components + one end-to-end run of the main flow (fake sign-in, test environment only) | Vitest, Playwright |

CI (GitHub Actions, every PR): ruff + tests for every service + UI build. CD on merge to `main`: build → ECR → deploy to EC2.

## 9. Key decisions
| Decision | Chosen | Alternatives considered |
|---|---|---|
| Service split | 4 Python services | 2 services (monolith); TS + Python (two toolchains) |
| Recommender | v1 content-based → v2 MovieLens MF, same API | CF on our own users only (cold start: too few users) |
| AI | Agent + RAG explanations | Generic chat (side feature, not a user need) |
| LLM | Claude + Titan on Bedrock | Anthropic API, OpenAI |
| Auth | Google sign-in + our JWT in an HttpOnly cookie | Own passwords; Cognito (both more work); JWT in `localStorage` (readable by injected scripts) |
| Profile update | Direct HTTP call | SQS (not needed at this traffic) |
| Movie embeddings | In the recommender's schema, made by its embed job | In catalog's `movies` (the recommender would fetch 5,000 vectors over HTTP at each recompute) |
| Match % | Two methods, toggled on "For you": predicted stars from the most similar rated movies (default), and the rank in the catalog | Only the rank (the best 50 were all 98–99 %); only the prediction (the user wanted to keep the raw score); scaled cosine (values bunch up around 50–70 %) |
| Database | Postgres + pgvector container on EC2, backups in S3 | RDS (not needed); separate vector DB |
