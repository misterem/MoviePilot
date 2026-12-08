# Plan: "Why you'll like it" (roadmap feature 6)

**Status:** approved 2026-12-08.

**Goal:** a short, personal reason on the For you top pick and on movie pages, grounded in the user's own ratings and the movie's text, cached, and traced in Langfuse. With Bedrock (or the ai service) down, everything else works as before. Spec FR5, NFR2, NFR5.

**Out:** the agent and Ask bar (feature 7), Recommender v2 (feature 8), explanations on the grid cards (the mockups show them only on the top pick and the movie page).

## Choices

| Choice | Proposed | Alternatives |
|---|---|---|
| Grounding: the user's ratings | Recommender returns the user's rated movies most like the target (cosine on the centered Titan vectors it already holds): up to 3 rated 4–5 ★, plus the most similar 1–2 ★ one if it is close. With no 4–5 ★ neighbour, the 3 nearest of any rating | All ratings in the prompt (long, unfocused); top-rated regardless of similarity (not about this movie) |
| How ai gets them | New `GET /recommendations/{user}/movies/{tmdb_id}/neighbours?limit=3` in the recommender, called by ai with the user's own session cookie (as the recommender calls users-ratings); returns `{tmdb_id, stars, similarity}` and the match % | An internal endpoint with the shared secret (could return anyone's ratings) |
| Grounding: the movie's text | Catalog's own fields: title, year, genres, director, first 5 cast, overview (one short paragraph). Neighbour titles from `GET /movies?ids=` | TMDB reviews fetched by the seed, chunked and embedded (`movie_chunks`): ~5,000 more TMDB calls, Titan in another service, and one movie's chunks fit in the prompt anyway, so retrieval among them adds nothing. Drop `movie_chunk` from the spec |
| Model | Claude Haiku 4.5 on Bedrock (`anthropic.claude-haiku-4-5`, the `bedrock-mantle` Messages API), max 300 tokens, through the Anthropic SDK's Bedrock client. The model id is a setting (`EXPLAIN_MODEL`) | Haiku 5.5 (first choice; not enabled for this account: "model does not exist"); Sonnet 5 (works, about twice the price, slower) |
| Prompt | System: write 2 sentences, second person, name 1–2 of the given rated movies with their stars, use only the facts given, no spoilers, no invented facts, no match % (the UI shows it). User: the target movie's facts and the rated neighbours as data | Free-form "explain why" (invents facts) |
| Cost and time | ~700 tokens in, ~80 out: about $0.001 per new explanation ($1 / $5 per million tokens); about 1–2 s | |
| Limits | Only with ≥ 10 ratings (the recommender's 409). At most 30 calls to Claude per user per clock hour, failed ones included (cached ones are free), counted in one atomic upsert; then `429 too_many_explanations` | No limit; a global daily cap |
| When made | When shown: the top pick and the movie page fetch it after the rest has loaded. Nothing ahead of time | Ahead of time for the top N after each recompute (calls Bedrock for lists nobody opens) |
| Cache | ai's own table `explanations`, key (user, movie, grounding hash): a hash of the neighbours with their stars, the movie's text, the prompt version and the model. A new rating changes the hash only if it changes what the explanation is based on | Key on the profile version, as the spec says (every rating would drop every cached explanation) |
| Langfuse | Langfuse Cloud, free Hobby plan. One trace per request, following Langfuse's best practices: retriever steps `retrieve-similar-rated-movies` and `fetch-movie-details`, cache hit or miss in metadata, and the generation from the Anthropic SDK's own OpenTelemetry tracing (prompt, output, model, tokens, latency; Langfuse prices them), so the call is traced once. Tracing is sent in the background and never fails a request. Off when the keys are empty (tests, CI) | Self-hosted (more containers on a 2 GB instance) |
| Bedrock locally | The same as the embed job: `AWS_BEARER_TOKEN_BEDROCK` or `AWS_PROFILE` + `AWS_REGION`, now also given to ai | |
| Bedrock on EC2 | Give ai the Bedrock API key already in SSM. No AWS change, if the key may call Claude (checked first with one call) | Instance role with `bedrock:InvokeModel` for Claude and hop limit 2: every container could then use the role (SSM secrets, backups) |
| Session check | `GET /explanations/{user}/{tmdb_id}` checks the session cookie (shared `sessions.read`); the user in the path must be the cookie's user, else 403 | |
| UI | Under "Why you'll like it": two grey placeholder lines while it loads; the text when it arrives; on any failure (Bedrock, ai, 429) the heading and lines go away quietly. No yellow (the text is not a score) | An error message (the explanation is extra; the page is complete without it) |

## Errors (ai)
`401 not_signed_in`, `403 not_your_profile`, `409 need_more_ratings` (passed on), `404 movie_not_found`, `429 too_many_explanations`, `503 explanation_unavailable` (Bedrock down, throttled or timed out after 10 s), `503 recommender_unavailable` / `catalog_unavailable` (2 s timeouts).

## What changes outside `services/ai`
- `services/recommender`: one new endpoint and its tests (`recommendations.py`), contract. Nothing else, so it does not get in the way of v2.
- `compose.yaml`, `infra/aws/put-secrets.sh` (asks for the Langfuse keys), `.env.example`, `web` (top pick and movie page), spec, roadmap, README.

## What you set up (I never read the values)
1. A Langfuse Cloud account and project (region US or EU). In `.env`: `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_HOST` (`https://us.cloud.langfuse.com` or `https://cloud.langfuse.com`).
2. On AWS: `infra/aws/put-secrets.sh --replace LANGFUSE_PUBLIC_KEY` (and the other two) once the PR is ready.

## Steps
1. One Bedrock call with the key in `.env`, to check access. Done: the key reaches Claude on `bedrock-mantle`; Haiku 4.5 and Sonnet 5 answer, Haiku 5.5 and Sonnet 5.5 do not.
2. Recommender neighbours endpoint, tests first.
3. ai: settings, `explanations` table and migration, clients for recommender and catalog, prompt and Bedrock client (fake in tests), cache, limit, Langfuse (fake in tests).
4. UI on the top pick and the movie page; Vitest.
5. Contracts, compose, `.env.example`, put-secrets, spec (RAG wording, `movie_chunk` removed, cache key), roadmap, README.
6. Run it: explanations on both screens, a cached second load, Bedrock down (bad region or blocked network) with the list still shown, ai stopped.
7. PR, walk-through; after merge, keys in SSM, check on the site and in Langfuse.

## Follow-up: sparkle and bullets (`feat/why-polish`)

- A sparkle icon (inline SVG, text colour, hidden from screen readers) before "Why you'll like it".
- The two sentences as two bullets. Claude writes each inside a `<point>` tag, which it follows reliably (asked for line breaks, it joined the sentences in 6 of 7 tries). The ai service stores them one per line, and the page shows each line as a bullet. An answer without tags is kept as one bullet. `PROMPT_VERSION` 5 makes the cached one-line answers again on their next view. The API does not change.

