# Plan: Recommender v1 (roadmap feature 4)

**Goal:** adaptive onboarding, a match % on For you and on movie pages, and a "For you" list, all from content embeddings made once through Bedrock.

**Out:** matrix factorization (v2), "Why you'll like it", the Ask bar and agent, AWS resources other than Bedrock calls, more or newer movies.

## Choices

| Choice | Chosen | Alternatives |
|---|---|---|
| Embedding model | Titan Text Embeddings V2 (`amazon.titan-embed-text-v2:0`), 1,024 dimensions, normalized | 512 or 256 dimensions (smaller, slightly less accurate); Cohere Embed (also on Bedrock) |
| Text per movie | `Released in year. Genres: … Directed by … Starring: first 5 cast. Overview`, without the title: with it, Titan matched title words (Arrival came out next to Invasion and The Discovery) | With the title (tried first); overview only (loses director and cast); plus reviews (feature 6 adds chunks) |
| Where vectors live | Recommender's own table `movie_vectors`, with each movie's popularity rank | `catalog.movies.embedding`, as the spec says (the recommender would have to fetch 5,000 vectors over HTTP for every recompute) |
| Who calls Bedrock | A recommender job, `docker compose run --rm embed`, that reads movies from catalog over HTTP | The ai service (it would then own data only the recommender uses) |
| Resuming | Stores a hash of each movie's text; a run skips movies whose text has not changed, saving every 50. Bedrock down or throttling: retries, then stops; run it again to continue | Bedrock batch inference (needs an S3 bucket, an AWS resource before feature 5) |
| Taste profile | Vectors are centered (catalog mean subtracted). Profile = Σ (stars − 3) × vector / Σ \|stars − 3\|, so 5★ pulls towards a movie, 1★ pushes away, 3★ is neutral. Only 3★ ratings: their plain mean | Plain mean of liked movies (ignores dislikes) |
| Match % | Rank of the movie's cosine similarity among the whole catalog, 1–99: "a better match than N % of the catalog" | Linear scaling of cosine (values bunch up around 50–70 %, a constant to tune) |
| When recomputed | On every rating change (users-ratings already calls `POST /profiles/{user}/recompute` with all ratings). The match for every movie is stored then, so reads are one indexed query (NFR3). After an embed run, the job recomputes every stored profile | On each read (slower); on a timer (stale) |
| Recompute protection | `Authorization: Bearer <INTERNAL_SECRET>`, compared in constant time | Blocking the path in Caddy (CI does not test Caddy) |
| User endpoints | Check our session cookie (moving `sessions.read` to `libs/common`); the user in the path must be the cookie's user, else 403 | An internal-only API behind users-ratings (one more hop) |

## Adaptive onboarding: `GET /recommendations/{user}/to-rate?limit=5`
- **Excluded:** every movie rated, answered "haven't seen", or on the watchlist. The recommender asks users-ratings (`GET /me/movies`, the same cookie, 1 s limit), so the answers are always current.
- **Candidates:** the 1,000 most popular movies not excluded (people have likely seen them); when they run out, the rest of the catalog.
- **Pick:** greedily, score = popularity − 0.5 × the highest similarity to any movie already answered or picked. So each next movie is well known but unlike what the user has rated or not seen, and every answer teaches something new. Not seen counts too: neighbours of a movie you have not seen are less likely seen.
- **UI:** shows the first movie, and fetches a new list after each answer, so the choice adapts at every step.

## API (recommender)
- `POST /profiles/{user}/recompute` (internal) → 204.
- `GET /recommendations/{user}?limit=50` → ranked `{tmdb_id, match_pct}` without rated movies; `409 need_more_ratings` under 10 ratings (with the count).
- `GET /recommendations/{user}/movies/{tmdb_id}` → `{match_pct}` for one movie, also for rated ones; 409 under 10 ratings.
- `GET /recommendations/{user}/to-rate?limit=5` → movie ids; works from 0 ratings.
- Before the embed job has run: 503 `embeddings_missing`.

## Screens (agreed mockups)
- **For you:** under 10 ratings, the progress tickets and "Rate movies", as now. From 10: the top pick as a large card (ticket with match %, title, facts, IMDb/Metacritic, Want to watch, Open movie), then a poster grid with a match ticket on each. No "Why you'll like it" and no Ask bar yet. Recommender down: "Your list could not be loaded" with Try again.
- **Movie page:** the yellow match ticket and "your match" next to the scores when signed in with 10+ ratings; under 10, a quiet "Rate N more to see your match"; recommender down: nothing.
- **Rate:** the movies come from to-rate instead of the popular list.

## Local setup for Bedrock (only the embed job needs it)
- A Bedrock API key that may call Titan Text Embeddings V2 (`AWS_BEARER_TOKEN_BEDROCK` in `.env`), or else an AWS profile in `~/.aws` that may (`AWS_PROFILE`), plus `AWS_REGION`. Only the embed job gets them; `~/.aws` is mounted read-only. The course's `students` group allows Claude and Nova but no embedding model, so the API key is the route used here.
- Cost: ~5,000 movies × ~200 tokens ≈ 1 M tokens ≈ $0.02. Time: a few minutes with 4 calls in parallel.

## Steps
1. Common session check; recommender tables (`movie_vectors`, `taste_profiles`, `recommendations`), migrations.
2. Profile math and match %, tests first with a fake embedder.
3. Recompute, recommendations, single match and to-rate endpoints.
4. Embed job with a Bedrock client; fake in tests; resume and failure tests.
5. UI: For you, movie page match, Rate feed.
6. Contracts, spec (vectors in the recommender, match % definition), roadmap, README, `.env.example`.
7. Run it: embed run stopped and resumed, recommender stopped (rating still saved, For you shows the error), latency of `GET /recommendations`.
