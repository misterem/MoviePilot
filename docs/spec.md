# MoviePilot — spec

## 1. Business
- **Product:** a taste.io-style movie recommender. Users rate movies they've seen and get a personal **match %** on every movie, plus recommendations.
- **Users:** casual movie watchers who waste time scrolling streaming catalogs and don't trust generic "top rated" lists.
- **Pain:** aggregate scores (IMDb, Metacritic) describe the average viewer, not *you*. MoviePilot predicts how much **you** will like a movie and says why.

## 2. Solution and scope
- Google sign-in, rate movies 1–5, watchlist
- Personal match % and a "For you" list
- "Why you'll like it" explanation per movie (RAG)
- "What should I watch?" natural-language agent
- Movie data from TMDB + IMDb/Metacritic scores and IMDb's languages from OMDB

## 3. User flow
A signed-out visitor's home page is a landing page: what MoviePilot does, three real posters with match tickets (illustrative numbers), an Ask AI bar typing example requests (a link to Ask), how it works in four steps, and the catalog's most popular movies. Its hero needs no API, so it still looks complete when users-ratings or EC2 is down; Browse and movie pages work signed out too.

1. **Sign in with Google:** users-ratings verifies Google's ID token, creates the user on first login, and issues our own JWT in an HttpOnly cookie (7 days; sign-out deletes it). Every service gets the cookie on the one origin and can check the JWT with the shared `JWT_SECRET`.
2. **Onboarding (adaptive):** start with a few well-known movies. After each answer, the next movies to rate come from the recommender, chosen using what you've answered so far (likely seen, and informative about your taste), not at random: among the 1,000 most popular movies not yet answered, each pick is well known but unlike the movies already answered or picked; once the user has a rating and the v2 model is loaded, the picks are instead the well-known movies v2 predicts they rate highest (see v2 below). Options per movie: 1–5 ★, "haven't seen", "add to watchlist". Each movie's poster, title and "More about it" link open the movie page, to read more before answering. From there, "Back to rating" (or the browser's Back) returns to the same movie with Undo's history, which is saved in that Rate entry of the browser history; Rate opened any other way starts without it. Recommendations unlock at 10 ratings. The same "rate more" feed stays available afterwards. Served by `GET /recommendations/{user}/to-rate`.
3. **For you:** ranked list with match %, IMDb/Metacritic scores; the top pick (and every movie page) says *Why you'll like it*. A toggle picks the method behind the list and its match %: "People like you" (v2, the default while its model is loaded), predicted rating or similarity. The browser remembers it, and the movie page follows it.
4. **Movie page:** details (with the spoken languages) + scores + match % + rate it. A new rating is saved → the profile is recomputed → the list refreshes.
5. **Ask:** "something like Arrival but lighter, under 2h" → agent → what it understood ("Looking for: …") and 3–5 picks, each with match %, a reason and Add to watchlist. Needs sign-in and 10 ratings.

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
    U->>W: rate, haven't seen, or add to watchlist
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
  AI->>Rec: rated movies most like it
  AI->>C: movie text
  AI-->>W: "Why you'll like it" (RAG, cached)
  Note over U,AI: 3. Ask the agent
  U->>W: "like Arrival, but lighter"
  W->>AI: POST /agent/ask
  AI->>R: GET /me/movies (needs 10 ratings)
  AI->>AI: parse into constraints (Claude)
  loop agent turns, until it answers
    AI->>C: search_movies, get_taste_profile
    AI->>C: get_recommendations: GET /movies/ids?filters
    AI->>Rec: POST /recommendations/{user}/rank (with based_on)
  end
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
  AI -- Claude --> BR[(Bedrock)]
  REC -- "embed job (Titan)" --> BR
```
| Service | Responsibility | Owns |
|---|---|---|
| **users-ratings** | Google sign-in, our JWT, ratings, watchlist, "haven't seen" answers; asks the recommender to recompute after each rating | `users`, `ratings`, `watchlist`, `not_seen` |
| **catalog** | Movie search/details from its own tables; a seed command fetches and refreshes TMDB data; hands out OMDB calls within the daily limit and stores the scores and languages | `movies`, `omdb_usage`; TMDB client |
| **recommender** | Movie embeddings (embed job), taste profile, match %, ranked recommendations and the rate feed; trains v2 offline (train job). **One API for every method and model version** | `movie_vectors`, `taste_profiles`, `recommendations`; the v2 model file (S3) |
| **ai** | LangGraph agent (`/agent/ask`) and RAG explanations (`/explanations`); Langfuse tracing | `explanations` cache, `explanation_usage`, `agent_usage`; Claude client |

Rules: one Postgres (a container on EC2) with **a schema per service**. A service never reads another's schema; it uses HTTP. Each service has its own Postgres role that can access only its schema, and its own Alembic migrations, run at startup. Each service publishes `contracts/openapi/<service>.json`. `libs/common` holds shared setup only (errors, health, settings, DB connection). The browser uses one origin: in production CloudFront serves the UI from S3 and forwards `/api/<service>/*` to the services (locally, Caddy does the same). Because every path under a service is forwarded, calls between services and from jobs carry a shared secret (`INTERNAL_SECRET`, `ENRICHER_SECRET`), and a user's own data is only under `/me`, taken from the session cookie.

**Recommender versions (a new one is a new `?method=` value; existing calls do not change):**
- **v1 content-based:** one embedding per movie (Titan Text Embeddings V2, 1,024 numbers, from year, genres, director, the first 5 cast members and the overview; the title is left out because Titan matches on its words), made once by the embed job (`docker compose run --rm embed`), which reads movies from catalog's API and skips movies whose text has not changed. Vectors are centered (the catalog mean subtracted). Profile = Σ (stars − 3) × vector / Σ |stars − 3|. Two methods, each with its own list and match %, chosen with `?method=`:
  - **predicted** (default): predicted stars scaled to 1–99 (5 ★ → 99, 3 ★ → 50): the stars of the 10 rated movies most like it, averaged by similarity and pulled towards the user's average when they are only a little alike; a rated movie is predicted from the others. Sorted by predicted stars, then by similarity to the profile.
  - **similarity**: the movie's rank in the catalog by cosine similarity to the profile, scaled to 1–99 (90 % = more alike than about 90 % of the catalog). Sorted by that similarity.

  Known limit of predicted: a user whose ratings are all the same (e.g. all 5 ★) gets that rating, so the same %, for every movie; similarity still ranks them.

  Recomputed on every rating change, storing every method's match for every movie. A method with no stored list answers 503 `profile_not_ready`, not an empty list. Lists missing a method (stored before it existed, or before the model file arrived) or made by another v2 model are rebuilt when the recommender starts. The model file is read only then, so the default method never moves to a model whose lists are not built yet.
- **v2 collaborative** (`?method=collaborative`, "People like you"): matrix factorization trained offline on **MovieLens 32M** (it has TMDB IDs), on the ratings of catalog movies only. A rating is explained as average + user bias + movie bias + user factors · movie factors (64 factors), learned by alternating least squares (NumPy, `docker compose run --rm train`). A new user is folded in with the same step as training: with the movie factors fixed, their factors and bias are one small least-squares fit to their stars (our 1–5 stars are on MovieLens' 0.5–5 scale). Predicted stars, clipped to 1–5, become match % as in predicted (5 ★ → 99); a rated movie is predicted without its own rating (leave-one-out, in closed form). Movies with fewer than 20 MovieLens ratings keep their v1 predicted stars. The model file (~1.5 MB) holds the movie factors and biases.
  - **Holdout:** MovieLens users are split 80 % training, 10 % validation (to choose the settings), 10 % test. Each test user with ≥ 20 catalog ratings is a new user: their earliest half, rounded to whole stars, is folded in and the later half predicted (also reported: only the first 10). RMSE on the later ratings; precision@10 = how many of the 10 best movies not folded in the user rated ≥ 4 ★ later. v1 is scored by the same code as the service. **The train job saves the model only if v2 beats v1** (lower RMSE than predicted, higher precision@10 than both v1 methods). Results on 18,743 test users (64 factors, regularization 0.05, 15 passes; about 30 min to train, 2 GB of memory). Half folded in: v2 RMSE **0.827** against 1.008 for v1 predicted (1.011 for the user's average), precision@10 **0.105** against 0.022 (predicted) and 0.067 (similarity). First 10 folded in: RMSE 0.932 against 1.156; precision@10 0.147 against 0.024 and 0.090. Known limit: recommending the most-rated movies scores higher on precision@10 (0.149 and 0.279), because MovieLens users mostly rate popular films; v2 is chosen for its predicted stars, which the match % is built from.
  - **Default:** `?method=` left out means collaborative while the model is loaded, else predicted; the response says which. Without the model, `?method=collaborative` answers 503 `model_missing` and the UI hides its button.
  - **Rate feed:** with the model and at least one rating, each of the 1,000 most popular unanswered movies scores popularity + predicted stars (both 0 to 1), highest first: people mostly watch what they expect to like, so these are likely seen. Simulated onboarding of 1,000 test users (the feed was chosen on these same users, so the numbers are not a held-out estimate) (`python -m recommender.feed_compare`; a movie counts as seen if the user rated it in MovieLens, and they answer 5 at a time until 10 ratings): the median user was asked **45** movies before a list, against 80 with the v1 feed; v2 RMSE afterwards 0.957 against 0.959. Its precision@10 afterwards falls (0.034 against 0.137), mostly because the feed asks about the very movies that count as hits (seen and liked), which then leave the list; whether users like the unseen movies shown instead cannot be measured offline. A third feed, the movies v2 is least sure about, gave better lists (RMSE 0.925, precision@10 0.200) but asked 130 movies at the median, and was dropped.

**AI features:**
- **Why you'll like it (RAG):** retrieve the user's rated movies nearest to the target by embedding (up to 3 rated 4–5 ★, plus the nearest 1–2 ★ one if it is closer than those; `GET /recommendations/{user}/movies/{id}/neighbours`, called with the user's cookie), and the target's text from catalog (genres, director, cast, overview), into Claude Haiku 4.5 on Bedrock → 2 sentences naming the rated movies, each in a `<point>` tag; stored one per line and shown as 2 bullets under a sparkle icon. Made when shown, cached per (user, movie, hash of model + prompt + grounding): a new rating makes a new one only if it changes what it is based on. At most 30 calls to Claude per user per clock hour and 80 per UTC day for all users together (`EXPLANATIONS_PER_DAY`), failed ones included (`429`); counted with one atomic upsert, so parallel requests cannot get past it, and no database connection is held while Claude writes. Bedrock gets one 4 s try, so the request ends within the page's 10 s wait; catalog's movies are fetched at the same time. Each request is one Langfuse trace `why-youll-like-it` (input the movie, output the text; metadata cached, based on, model, prompt version, with an error level when Bedrock fails): two retriever steps, then the Claude call as a generation traced by the Anthropic SDK (prompt, answer, model, tokens; Langfuse prices them).
- **What should I watch? (LangGraph agent, `POST /agent/ask`):** a graph of four nodes, each Claude call made with the Anthropic SDK's tool use (Claude Haiku 4.5 on Bedrock, the same client set-up as above):
  - **parse:** Claude must call `set_constraints`: movies named as examples, genres to include and exclude (a mood becomes exclusions: "lighter" rules out Horror, War, Thriller and Crime), years, minimum and maximum runtime, main languages, the one most of the film is in (ISO 639-1: "Japanese" is `ja`; a country means its main language), mood, a one-line summary shown as "Looking for: …", and whether the request is about movies at all (if not, `422 not_a_movie_request`; a request naming a genre, mood, language, country, person, movie or a "best of" always is).
  - **agent ⇄ tools:** Claude gets the constraints and must call a tool every turn; the tools of one turn run at the same time, as the user (their session cookie). A tool input with a field that does not exist is an error Claude sees, not a silently wider search; a call that already answered is not run again (Claude is told its result is above). The prompt keeps `like` for movies the request names, never as a stand-in for a filter.
    - `search_movies(query)`: catalog `GET /movies?query=`, to find the id of a movie named.
    - `get_taste_profile()`: the user's 4–5 ★ and 1–2 ★ movies with their stars (users-ratings `GET /me/movies`, titles from catalog).
    - `get_recommendations(genres, exclude_genres, min_year, max_year, min_runtime, max_runtime, languages, like, limit)`: catalog `GET /movies/ids` returns every movie that passes the filters; the recommender's `POST /recommendations/{user}/rank` orders them by the user's match % (the method picked on For you), leaving out rated ones. With `like`, it first keeps the 50 most like those movies by embedding. Each with its facts, match % and `based_on`: the user's 3 rated movies most like it, with their stars, chosen as "Why you'll like it" chooses them (the same function, one matrix product for the whole list). Claude writes each reason from these, in its answer, so there is no Claude call or extra turn per pick.
    - `answer(picks)`: ends the loop.
  - **finish:** keeps only picks that `get_recommendations` returned, each once, at most 5.

  **Time (NFR3):** the request has 13 s, loading the user's ratings included. Each Claude call gets the time left (at most 8 s; parsing at most 5 s) and one try; a turn's tools stop waiting when only the 4 s kept for the answer are left (a call still running is reported to Claude as timed out); with under 4 s left, or on the 8th turn, Claude must answer. If the answer does not come (out of time, Bedrock fails, or no pick from the movies found), the 3 best matches that `get_recommendations` found are given, with a plain reason, and the trace gets a warning; with none found, out of time is `504 agent_timeout`. Usually 3–4 Claude calls (parse, then search and taste, recommend, answer), 5–8 s, about $0.02. **Limits:** sign-in and 10 ratings (checked before any Claude call, `409 need_more_ratings`); 5 requests per user per clock hour (`ASKS_PER_HOUR`, `429 too_many_requests`) and 12 per UTC day for all users together (`ASKS_PER_DAY`, `429 daily_limit_reached`), failed ones included, counted like explanations; 3–200 characters. Bedrock down is `503 agent_unavailable`; a tool that fails is reported to Claude, which can go on without it, but if no recommendation could be fetched at all the answer is `503 agent_unavailable`, not an empty list (an empty list means no movie passes the filters). Claude's output is checked leniently: an unknown genre, a 4th title or a malformed pick is left out, not a failed request. **Langfuse:** one trace `what-should-i-watch` of type agent per request (input the request, output the summary and picks; metadata model, turns, seconds), with `parse-request`, each Claude call as a generation and each tool call as a tool observation (input and output); an error level for timeouts and Bedrock failures. Later: the same tools exposed via **MCP**.

## 5. Requirements
| # | Functional |
|---|---|
| FR1 | Sign in with Google; the account is created on first login |
| FR2 | Search movies (ignores accents and punctuation); view details with TMDB, IMDb and Metacritic scores |
| FR3 | Rate 1–5, change/remove a rating, add to watchlist |
| FR3b | "Rate more" feed suggests movies to rate based on the user's ratings so far |
| FR4 | After ≥ 10 ratings, show "For you" with match % per movie, and match % on any movie page |
| FR5 | "Why you'll like it" explanation on the top pick and movie pages, grounded in the user's ratings |
| FR6 | Natural-language ask → 3–5 picks with reasons |

| # | Non-functional |
|---|---|
| NFR1 | Errors use RFC 7807 `application/problem+json` with a stable `type` code |
| NFR2 | Degrade, don't fail: TMDB down → no effect, the site reads only stored data; OMDB missing → scores shown as "—"; Bedrock or ai down → list still shown, explanation left out, Ask says it has no answer right now; < 10 ratings → `409 need_more_ratings`; no embedding for any rated movie → `503 profile_not_ready`; v2 model file missing → v1 is the default, `503 model_missing` for collaborative |
| NFR3 | `GET /recommendations` p95 < 500 ms (precomputed); agent answer < 15 s |
| NFR4 | OMDB ≤ 1,000 calls per UTC day: runs reserve calls in catalog before making them, 980 a day (20 are kept for a run that crosses midnight). TMDB data stored, refreshed by re-running the seed |
| NFR5 | Every Claude call traced in Langfuse (prompt, output, latency, cost). The embed job's Titan calls, a one-off batch, are not traced |
| NFR6 | Secrets in SSM Parameter Store; no keys in the repo |
| NFR7 | A rating is saved even if the recompute call fails (2 s timeout); the next recompute uses all ratings |
| NFR8 | Data survives EC2 stop or termination (separate EBS volume). `pg_dump` to S3 at boot, before deploys, every 2 h and at shutdown: losing the disk costs at most ~2 h of running time |
| NFR9 | The site runs all the time, on one instance. After a restart every service comes back without manual steps; an email says when one has been down for 15 minutes |
| NFR10 | At most $30 a month: daily limits on AI use, and a budget that takes Bedrock away when it is used up |

## 6. Data model
```mermaid
erDiagram
  USER ||--o{ RATING : gives
  USER ||--o{ WATCHLIST : saves
  USER ||--o{ NOT_SEEN : "haven't seen"
  MOVIE ||--o{ RATING : receives
  MOVIE ||--o| MOVIE_VECTOR : "embedding"
  USER ||--|| TASTE_PROFILE : has
  USER ||--o{ RECOMMENDATION : gets
  USER ||--o{ EXPLANATION : reads
```
| Entity | Key fields |
|---|---|
| user | id, google_sub (unique), email, name, created_at |
| movie | tmdb_id (PK), imdb_id, title, year, runtime, genres[], director, cast[], overview, poster_path, original_language (ISO 639-1, from the production), spoken_languages[] (ISO 639-1 in TMDB's order, with no main one; null until fetched, empty when TMDB lists none), imdb_languages[] (OMDB's names in IMDb's order, main one first; null until the OMDB job fetched the movie since it was added), main_language (ISO 639-1 of the first IMDb language, through a fixed name table; null when unknown), search_text, tmdb_score, tmdb_votes, tmdb_fetched_at, imdb_rating, metacritic, omdb_attempted_at, omdb_fetched_at. original_language and spoken_languages are filled by the seed, or once by `python -m catalog.languages` for movies stored before them. The movie page shows imdb_languages, else spoken_languages; the agent's language filter uses main_language, else original_language |
| movie_vector | tmdb_id (PK), popularity_rank, text_hash, embedding vector, centered vector, embedded_at. Owned by the recommender |
| omdb_usage | day (PK), calls |
| rating | user_id, tmdb_id, stars (1–5), updated_at — PK (user_id, tmdb_id). Saving one clears the movie from `not_seen` and `watchlist` |
| watchlist | user_id, tmdb_id, added_at — PK (user_id, tmdb_id) |
| not_seen | user_id, tmdb_id, answered_at — PK (user_id, tmdb_id). "Haven't seen" answers, so the rate feed does not ask again; refused for a rated movie |
| taste_profile | user_id, ratings (all, as last sent), rating_count, ratings_as_of (when users-ratings read them; an older recompute is ignored), vector, version, updated_at |
| explanation | user_id, tmdb_id, grounding_key, text, based_on[], model, created_at — PK (user_id, tmdb_id, grounding_key). Owned by ai |
| explanation_usage | user_id, hour, made — PK (user_id, hour). Calls to Claude per clock hour, for the limit. Owned by ai |
| agent_usage | user_id, hour, made — PK (user_id, hour). Agent requests per clock hour, for the limit. Owned by ai |
| recommendation | user_id, method, tmdb_id, match_pct, rank (1 = best in that method's list; the list is sorted by it), model_version, computed_at. One row per movie and method, rated ones included, so any movie page has a match |

Catalog seed: the ~5,000 movies with the most TMDB votes that are also in MovieLens 32M (ends October 2023). OMDB scores fill in over ≥ 6 days; runs missed while the site is down resume later.

## 7. Cloud architecture
The site is one CloudFormation stack, `infra/aws/moviepilot.yaml`, in `us-east-1`, in an AWS account of its own. What belongs to the account rather than the site (budget, alert emails, GitHub's sign-in provider) is a second small one, `infra/aws/account.yaml`.
```mermaid
flowchart TB
  B[Browser] -- "HTTPS, our subdomain" --> CF[CloudFront + ACM certificate]
  CF -- "UI files" --> S3w[(S3: the React build)]
  CF -- "/api/service/*, secret header" --> S1 & S2 & S3s & S4
  GH[GitHub Actions] -- "OIDC role: push images" --> ECR[(ECR)]
  GH -- "release files" --> S3b
  GH -- "UI build" --> S3w
  GH -- "deploy via SSM Run Command, if running" --> EC2
  subgraph AWS
    subgraph EC2[EC2 t4g.small + Elastic IP, docker compose]
      S1[users-ratings]
      S2[catalog]
      S3s[recommender]
      S4[ai]
      PG[(Postgres + pgvector)]
    end
    EBS[(EBS data volume)]
    EB[EventBridge Scheduler, every 6 h] --> L[Lambda omdb-enricher]
    S3b[(S3: backups, release files)]
    BR[Bedrock]
    SSM[SSM Parameter Store]
    CW[CloudWatch logs, alarms]
    SNS[SNS: alert emails]
  end
  PG --> EBS
  ECR -- pull on boot and deploy --> EC2
  EC2 --> S3b & SSM & CW
  S3s -. "embed job, Bedrock role" .-> BR
  S4 -. "Claude, Bedrock role" .-> BR
  L -- "HTTPS + ENRICHER_SECRET" --> CF
  L --> SSM
  CW --> SNS
  S4 --> LF[Langfuse Cloud]
```
- **Instance:** `t4g.small` (ARM, 2 GB, plus 2 GB swap), Amazon Linux 2023. A 16 GB root disk, and a separate 10 GB data volume for Postgres, kept when the instance is deleted (to give it to a new instance through the stack, detach it first; see the README). The services publish ports 8001–8004, open only to CloudFront's addresses (its managed prefix list); shell access is through SSM Session Manager (no SSH).
- **Domain:** a subdomain we own points (CNAME, on Netlify) to the CloudFront distribution. Its certificate comes from ACM, validated by a DNS record on Netlify and renewed by ACM. The domain lives in SSM (`SITE_ADDRESS`), not in the repo; the template reads it from there.
- **Front (CloudFront):** the default path serves the React build from a private S3 bucket that only this distribution can read; a CloudFront Function sends client routes (paths without a file extension) to `index.html`. Built files are cached for a year (new names each release), `index.html` is checked on every visit. `/api/<service>/*` goes to that service's port on the instance, uncached, with every cookie, header and query string; a second function strips the `/api/<service>` prefix (uvicorn's `--root-path` puts it back) and answers 404 `problem+json` for internal and unknown paths. Both functions run in CI (Node). CloudFront adds a secret header (`ORIGIN_SECRET`, SSM), and the services refuse a request that came through CloudFront without it, so another distribution pointed at the instance gets `403 forbidden_origin`. Errors from the services pass through unchanged; when a service or the instance is down, CloudFront answers 502/504 itself (HTML; the UI reads only the status). With the instance stopped, the UI still loads and shows its "could not load" states. The stack's `Edge` parameter builds this in steps: certificate, distribution at its own address (`preview`, to test), then the site's domain (`on`).
- **Secrets:** SSM Parameter Store under `/moviepilot/` (`infra/aws/put-secrets.sh` creates them). At boot and each deploy they are written to a root-only `.env` on a RAM disk.
- **Boot** (`moviepilot.service`, `infra/aws/ec2/boot.sh`): sync the release files from S3 → secrets from SSM → pull images from ECR (if that fails, the images on disk) → copy the v2 model file from S3 to the data volume (if that fails, the copy on disk; without one the site runs as v1; if it changed, the recommender is restarted once everything is up, because Docker may have started it before the copy) → get the Bedrock role's credentials → start Postgres → if the database has no movies (a new volume), restore the newest backup from S3 → start the rest → back up. If S3 cannot be asked, the boot fails and systemd tries again (every 5 minutes, at most 10 times); it never takes "no answer" for "no backup".
- **Backups:** `pg_dump` to S3 at boot, before each deploy, every 2 h and when the instance stops, kept 14 days; the first one of each month is also kept for a year. A database without movies is never backed up, so an empty one cannot replace a real backup. A restore replaces the four schemas with all that is in them, so an older backup fits a newer release (the migrations then run again). It always starts the services again; a failed one leaves the old data (one transaction). `restore.sh` restores the newest or a named one; `restore.sh --check` restores into a scratch database and compares row counts.
- **Deploy** (on merge to `main`, `infra/aws/release.sh`): GitHub Actions signs in with an OIDC role trusted only for `main` of this repo (no AWS keys in GitHub), builds ARM images, pushes them to ECR, uploads the release files to S3 and updates the Lambda. If the instance is running, SSM Run Command copies the model file, restores the database if it is empty (like a boot), backs up and moves the services to the new images (restarting the recommender if the model file changed); if it is stopped, its next boot does. Then the UI build goes to its S3 bucket and `index.html` is refreshed at the edge (after the services, so the new UI does not call an API that is not there yet). A new model file is uploaded by hand (`infra/aws/put-model.sh`) after the train job saved it. CI never starts the instance.
- **OMDB job:** a Lambda (container image), every 6 hours; a run lasts at most 15 minutes, so runs do not overlap. It reads its secrets from SSM and calls catalog through CloudFront. It stops reserving 7.5 minutes before its 15-minute limit (the slowest batch takes 400 s). While the site is down catalog is unreachable and the run ends without an error; catalog's daily count keeps every UTC day under the limit. Movies fetched before the languages were kept are handed out again once, most voted first.
- **Access:** EC2 uses an IAM instance role (no static keys), with a metadata hop limit of 1 so containers cannot use it. That role reads every secret, so ai and the embed job get another one, `moviepilot-bedrock`, which may only call our two models: a timer on the instance writes its one-hour credentials to a RAM disk every 20 minutes, mounted read-only into those two containers, and the AWS SDK reads them again before they expire (`credential_process`). A Bedrock API key in SSM, if there is one, is used instead.
- **Internal endpoints:** CloudFront answers 404 for `/api/recommender/profiles/*` (users-ratings calls it directly on the Docker network), on top of its shared secret. The OMDB endpoints stay reachable for the Lambda and need `ENRICHER_SECRET`. The services trust `X-Forwarded-*` because only CloudFront reaches their ports.
- **Monitoring:** every 5 minutes the instance reports to CloudWatch whether the four services answer and the Bedrock credentials are fresh, and how full the disks are. Alarms email (SNS) when it reports a problem for 15 minutes or nothing at all for about 25, a disk is over 80 % full, no backup has reached S3 for 5 hours or a little more, over 20 % of CloudFront's answers are 5xx for 15 minutes, or an OMDB run fails. Not noticed: a DNS or certificate problem.
- **Cost limits:** the ai service's daily limits keep AI use near $10 a month. Behind them, a $30 budget (credits not counted) emails at 50, 80 and 100 % and, at 100 %, attaches a policy to the Bedrock role that denies Bedrock. Billing data is hours late, so the budget alone would not cap the cost.
- **Lab:** the same template with `Environment=lab` makes a second site in the course's account, only to try a feature on AWS: Bedrock through an API key (that account's rules block Titan for roles), no alarms, no real users' data (every admin there can read it), and the account stops the instance three times a day. Scripts run by hand must name the account and ask before changing the live one.
- **Upkeep:** once a month `infra/aws/monthly.sh` checks that the newest backup can be restored, updates the operating system and restarts. Not automatic: a restart that goes wrong needs someone there.
- **Cost:** about $19 a month (instance, disks, public IPv4; ECR, S3, Lambda and logs under $1.50), about $6–7 while AWS's `t4g.small` free trial lasts (until the end of 2027), plus AI use. CloudFront, its functions, the certificate and the alarms fit in the free tier.

## 8. Test plan
| Level | What | Tools |
|---|---|---|
| Unit | Profile math, match % scaling, error mapping, agent nodes | pytest |
| Service | Each API against a real Postgres; TMDB/OMDB/Google mocked; rating saved when the recommender is down | pytest + testcontainers, httpx mock transport |
| AWS mocks | OMDB Lambda config from SSM; backup and restore scripts against a real Postgres with S3 faked; the model file copy from S3; the Bedrock credentials, read by the AWS SDK like in the container; the health report; the scripts' account check | moto |
| Recovery | Restore the newest backup into a scratch database and restart the instance | monthly, `infra/aws/monthly.sh` |
| LLM | Bedrock stubbed with a fake; for fixed prompts, a scripted fake model's tool calls must reach the right services with the right filters, and the results must come back to it | pytest, a scripted fake with the Bedrock client's interface |
| Contract | Responses match `contracts/openapi/*.json` | schemathesis |
| Model quality | v1 vs v2 on a MovieLens holdout (RMSE, precision@10); v2 saved only if it wins. CI trains on a small fixture | train job |
| UI | Components; the main flow end to end (sign in, rate 10, For you, movie page, Why you'll like it, Ask) the same with ai down, and Rate's buttons on screen on a phone, on a test stack (`compose.e2e.yaml`: its own database and port, 60 made-up movies, fake Google sign-in, Claude and embeddings switched on by `E2E_FAKES`, which users-ratings refuses with secure cookies) | Vitest, Playwright (`scripts/e2e.sh`) |

CI (GitHub Actions, every PR): ruff + tests for every service + UI lint, tests and build; the end-to-end test; shellcheck, cfn-lint, the CloudFront Functions (run in Node) and the Caddyfile. CD on merge to `main`: the same checks → ARM images → ECR → deploy to EC2 (see section 7).

## 9. Key decisions
| Decision | Chosen | Alternatives considered |
|---|---|---|
| Service split | 4 Python services | 2 services (monolith); TS + Python (two toolchains) |
| Recommender | v1 content-based → v2 MovieLens MF, same API | CF on our own users only (cold start: too few users) |
| AI | Agent + RAG explanations | Generic chat (side feature, not a user need) |
| Agent | LangGraph graph whose nodes call Claude's tool use through the Anthropic SDK (the same client and tracing as explanations); catalog filters, the recommender ranks | LangChain chat models and a prebuilt ReAct agent (a second client and tracing path); filters in the recommender (it would need catalog's movie facts) |
| LLM | Claude (Haiku 4.5) + Titan on Bedrock | Anthropic API, OpenAI; Haiku 5.5 (not enabled for the account) |
| Auth | Google sign-in + our JWT in an HttpOnly cookie | Own passwords; Cognito (both more work); JWT in `localStorage` (readable by injected scripts) |
| Profile update | Direct HTTP call | SQS (not needed at this traffic) |
| Movie embeddings | In the recommender's schema, made by its embed job | In catalog's `movies` (the recommender would fetch 5,000 vectors over HTTP at each recompute) |
| v2 model | Own ALS in NumPy, fold-in by the same step, on catalog movies' MovieLens ratings; file on the data volume, copied from S3 | Surprise SVD (slow on 32 M ratings), `implicit` (for clicks, not stars), PyTorch (large); the file inside the image (rebuilt per model) |
| Match % | Three methods, toggled on "For you": v2 collaborative (default while its model is loaded), predicted stars from the most similar rated movies, and the rank in the catalog | Only the rank (the best 50 were all 98–99 %); only the prediction (the user wanted to keep the raw score); scaled cosine (values bunch up around 50–70 %) |
| Database | Postgres + pgvector container on EC2, backups in S3 | RDS (not needed); separate vector DB |
| Front door | CloudFront with an ACM certificate; the UI in S3; the services' ports open only to CloudFront, plus a secret header | Caddy on EC2 (the first version; the course staff asked for AWS services: Caddy is still the local front); an ALB (+$25 a month, cannot strip prefixes or serve the UI); API Gateway (a second router behind CloudFront) |
| Bedrock access in production | An IAM role with one-hour credentials for two containers | A long-term API key (AWS advises it only for trying things out; the first version, because the course account allowed nothing else); the instance's own role in the containers (it reads every secret) |
| Infrastructure | CloudFormation; GitHub Actions through an OIDC role | Scripts of CLI calls; CDK/Terraform (another toolchain); AWS keys in GitHub |
| Instance | `t4g.small` (ARM) with swap; images built on GitHub's ARM runners | `t3.small` (x86, dearer); building on the instance |
