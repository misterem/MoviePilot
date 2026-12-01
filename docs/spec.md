# MoviePilot — spec

## 1. Business
- **Product:** a taste.io-style movie recommender. Users rate movies they've seen and get a personal **match %** on every movie, plus recommendations.
- **Users:** casual movie watchers who waste time scrolling streaming catalogs and don't trust generic "top rated" lists.
- **Pain:** aggregate scores (IMDb, RT) describe the average viewer, not *you*. MoviePilot predicts how much **you** will like a movie and says why.

## 2. Solution and scope
| Core features |
|---|
| Sign up, rate movies 1–5, watchlist |
| Personal match % and a "For you" list |
| "Why you'll like it" explanation per movie (RAG) |
| "What should I watch?" natural-language agent |
| Movie data from TMDB + IMDb/RT/Metacritic from OMDB |

## 3. User flow
1. **Sign up / log in** → JWT.
2. **Onboarding (adaptive):** start with a few well-known movies. After each rating, the next movies to rate come from the recommender, chosen using what you've rated so far (likely seen, and informative about your taste), not at random. Options per movie: 1–5 ★, "haven't seen", "want to watch". Recommendations unlock at 10 ratings. The same "rate more" feed stays available afterwards. Served by `GET /recommendations/{user}/to-rate`.
3. **For you:** ranked list with match %, IMDb/RT/Metacritic scores; expand → *Why you'll like it*.
4. **Movie page:** details + scores + match % + rate it. A new rating goes to an SQS event → the profile is recomputed → the list refreshes.
5. **Ask bar:** "something like Arrival but lighter, under 2h" → agent → 3–5 picks with reasons.

```mermaid
sequenceDiagram
  actor U as User
  participant W as Web UI
  participant R as users-ratings
  participant Q as SQS
  participant Rec as recommender
  participant C as catalog
  participant AI as ai
  Note over U,AI: 1. Onboarding (adaptive)
  loop until 10 ratings (also the "rate more" feed later)
    W->>Rec: GET /recommendations/{user}/to-rate
    Rec-->>W: next movies to rate
    U->>W: rate, skip, or want to watch
    W->>R: POST /ratings
    R->>Q: RatingCreated
    Q-)Rec: recompute taste profile (async)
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
  USR -- RatingCreated --> SQS[(SQS)] --> REC
  REC --> CAT
  REC --> USR
  AI --> REC
  AI --> CAT
  AI --> USR
  CAT --> TMDB[(TMDB API)]
  LMB[Lambda omdb-enricher] --> CAT
  LMB --> OMDB[(OMDB API)]
  AI --> BR[(Bedrock: Claude + Titan)]
```
| Service | Responsibility | Owns |
|---|---|---|
| **users-ratings** | Accounts, JWT auth, ratings, watchlist; publishes `RatingCreated` | `users`, `ratings`, `watchlist` |
| **catalog** | Movie search/details; TMDB fetch + cache; stores OMDB scores | `movies`, `movie_chunks`; TMDB client |
| **recommender** | Taste profile + match % + ranked recommendations. **Same API across model versions** | `taste_profiles`, `recommendations`; model artifact in S3 |
| **ai** | LangGraph agent (`/agent/ask`) and RAG explanations (`/explanations`); Langfuse tracing | `explanations` cache; Bedrock client |

Rules: one RDS instance with **a schema per service**. A service never reads another's schema; it uses HTTP. Each service publishes `contracts/openapi/<service>.json`.

**Recommender versions (swap without API change):**
- **v1 content-based:** movie embedding (Titan, from overview + genres + director + cast). Profile = rating-weighted mean of rated movies' vectors. Match % = scaled cosine similarity.
- **v2 collaborative:** matrix factorization trained offline on **MovieLens 32M** (has TMDB IDs). A new user is folded in from their ratings → predicted stars → match %.

**AI features:**
- **Why you'll like it (RAG):** retrieve the user's top-rated movies nearest to the target (pgvector), plus the target's plot/review chunks, into Claude → 2-sentence reason. Cached per (user, movie, profile version).
- **What should I watch? (LangGraph agent):** parse the request into constraints → tools `search_movies`, `get_taste_profile`, `get_recommendations(filters)`, `explain_match` → 3–5 picks. Later: the same tools exposed via **MCP**.

## 5. Requirements
| # | Functional |
|---|---|
| FR1 | Register/login with email + password |
| FR2 | Search movies; view details with TMDB, IMDb, RT and Metacritic scores |
| FR3 | Rate 1–5, change/remove a rating, add to watchlist |
| FR3b | "Rate more" feed suggests movies to rate based on the user's ratings so far |
| FR4 | After ≥ 10 ratings, show "For you" with match % per movie |
| FR5 | Show match % on any movie page |
| FR6 | "Why you'll like it" explanation for a recommended movie |
| FR7 | Natural-language ask → 3–5 picks with reasons |

| # | Non-functional |
|---|---|
| NFR1 | Errors use RFC 7807 `application/problem+json` with a stable `type` code |
| NFR2 | Degrade, don't fail: TMDB down → cached data; OMDB missing → scores shown as "—"; Bedrock down → list still shown, no explanation; < 10 ratings → `409 need_more_ratings` |
| NFR3 | `GET /recommendations` p95 < 500 ms (precomputed); agent answer < 15 s |
| NFR4 | OMDB ≤ 1,000 calls/day (scheduled batches); TMDB results cached |
| NFR5 | Every LLM call traced in Langfuse (prompt, output, latency, cost) |
| NFR6 | Secrets in SSM Parameter Store; no keys in the repo |
| NFR7 | Failed SQS messages go to a DLQ after 3 tries |

## 6. Data model
```mermaid
erDiagram
  USER ||--o{ RATING : gives
  USER ||--o{ WATCHLIST : saves
  MOVIE ||--o{ RATING : receives
  MOVIE ||--o{ MOVIE_CHUNK : "plot/review text"
  USER ||--|| TASTE_PROFILE : has
  USER ||--o{ RECOMMENDATION : gets
```
| Entity | Key fields |
|---|---|
| user | id, email, password_hash, created_at |
| movie | tmdb_id (PK), imdb_id, title, year, runtime, genres[], director, cast[], overview, poster, tmdb_score, imdb_rating, rt_score, metacritic, omdb_fetched_at, embedding vector |
| rating | user_id, tmdb_id, stars (1–5), updated_at — PK (user_id, tmdb_id) |
| watchlist | user_id, tmdb_id, added_at |
| movie_chunk | id, tmdb_id, kind (plot/review), text, embedding vector |
| taste_profile | user_id, vector, top_genres, rating_count, version, updated_at |
| recommendation | user_id, tmdb_id, match_pct, model_version, computed_at |

Catalog seed: ~5,000 popular movies that are both in TMDB and MovieLens. OMDB enrichment is spread over ~5 days by the scheduled Lambda.

## 7. Cloud architecture
```mermaid
flowchart TB
  GH[GitHub Actions] -- push images --> ECR[(ECR)]
  GH -- deploy via SSM --> EC2
  subgraph AWS
    subgraph EC2[EC2 — docker compose]
      NG[nginx + React build]
      S1[users-ratings]; S2[catalog]; S3s[recommender]; S4[ai]
    end
    RDS[(RDS Postgres + pgvector)]
    SQS[(SQS + DLQ)]
    EB[EventBridge schedule] --> L[Lambda omdb-enricher]
    S3b[(S3: model artifacts, MovieLens)]
    BR[Bedrock]
    SSM[SSM Parameter Store]
    CW[CloudWatch logs]
  end
  EC2 --> RDS & SQS & S3b & BR & SSM & CW
  L --> S2
  S4 --> LF[Langfuse Cloud]
```
EC2 accesses AWS through an IAM instance role (no static keys).

## 8. Test plan
| Level | What | Tools |
|---|---|---|
| Unit | Profile math, match % scaling, error mapping, agent nodes | pytest |
| Service | Each API against a real Postgres; TMDB/OMDB mocked | pytest + testcontainers, respx |
| AWS mocks | SQS publish/consume, S3 model load | moto |
| LLM | Bedrock stubbed with a fake LLM; assert the agent calls the right tools for fixed prompts | LangChain fake chat model |
| Contract | Responses match `contracts/openapi/*.json` | schemathesis |
| Model quality | v1 vs v2 on a MovieLens holdout (RMSE, precision@10) | offline script |
| UI | Components + one end-to-end run of the main flow | Vitest, Playwright |

CI (GitHub Actions, every PR): ruff + tests for every service + UI build. CD on merge to `main`: build → ECR → deploy to EC2.

## 9. Key decisions
| Decision | Chosen | Alternatives considered |
|---|---|---|
| Service split | 4 Python services | 2 services (grows into a monolith); TS + Python (two toolchains) |
| Recommender | v1 content-based → v2 MovieLens MF, same API | CF on our own users only (cold start: too few users) |
| AI | Agent + RAG explanations | Generic chat (side feature, not a user need) |
| LLM | Claude + Titan on Bedrock | Anthropic API, OpenAI |
| Auth | JWT in users-ratings | Cognito (more setup; can swap later) |
| Vector store | pgvector in RDS | Separate vector DB |
