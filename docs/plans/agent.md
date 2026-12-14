# Plan: "What should I watch?" agent (roadmap feature 7)

**Status:** approved 2026-12-09.

**Goal:** a request in plain words returns 3–5 picks with reasons within 15 s (NFR3), traced in Langfuse; tests check the tool calls for fixed prompts. Spec FR6.

**Out:** MCP (left for later, as the spec says), changes to the recommender models or "Why you'll like it", feature 9 polish.

## Choices

| Choice | Chosen | Alternatives |
|---|---|---|
| Graph | LangGraph: `parse → agent ⇄ tools → finish`. parse forces a `set_constraints` tool call; agent must call a tool each turn and ends with `answer`; tools run one turn's calls at the same time; finish keeps only picks that came out of `get_recommendations`, each once, at most 5 | A fixed pipeline with one Claude call at the end (not an agent); a prebuilt ReAct agent on LangChain chat models (a second client and tracing path) |
| Tools | `search_movies` (catalog search), `get_taste_profile` (users-ratings `/me/movies` + catalog titles), `get_recommendations(filters, like)` (new catalog `GET /movies/ids` + new recommender `POST /recommendations/{user}/rank`), `explain_match` (recommender neighbours + catalog titles; Claude writes the reason in its answer) | Filters in the recommender (it does not own movie facts); a Claude call per explanation (slower, dearer) |
| `like` | The recommender keeps the 50 given movies most like the named ones (cosine of the centered embeddings to their mean), then orders by match % | Order by similarity alone (ignores the user's taste) |
| Model | Claude Haiku 4.5 on Bedrock (`AGENT_MODEL`), same client set-up and key as feature 6. Tool use checked on `bedrock-mantle` first: about 1.1 s a call when warm | Sonnet 5 (about twice the price, slower) |
| Time | 13 s for the run; each call gets the time left, at most 8 s, one try; under 4 s left or the 6th turn forces `answer`; out of time `504 agent_timeout`. Measured 6.5–7.5 s | |
| Cost | Measured about $0.018 a request (≈ 13k tokens in, 1k out over 5 calls) | |
| Limits | Sign-in (`401`), 10 ratings checked before any Claude call (`409`), 30 requests per user per clock hour (`ASKS_PER_HOUR`; first 10, raised after testing), failed included (`429 too_many_requests`, `ai.agent_usage`, same atomic upsert as explanations, now shared in `usage.py`), 3–200 characters, off-topic `422 not_a_movie_request` | |
| UI | Ask page as in the mockup: input and Ask, "Looking for: …", picks with poster, yellow match ticket, title, year and runtime, reason, Want to watch. No streaming: "Asking…", grey rows and "can take up to 15 seconds"; 20 s browser timeout. Errors in words, the request kept. The last answer kept in session storage | Streaming (SSE): more moving parts for little gain |
| Langfuse | One trace `what-should-i-watch` (type agent) per request; `parse-request` chain; Claude calls as generations through the SDK's OpenTelemetry; each tool call a `tool` observation with input and output; error level on timeout and Bedrock failures | |
| Tests | A scripted fake model with the Bedrock client's interface; for fixed prompts, the services faked over HTTP check which were called with which filters, and what came back to the model | LangChain's fake chat model (we do not use LangChain models) |

## Errors (ai)
`401 not_signed_in`, `409 need_more_ratings`, `422 not_a_movie_request` / `validation_error`, `429 too_many_requests`, `503 agent_unavailable` / `users_ratings_unavailable`, `504 agent_timeout`.

## Checked locally
- Real requests: 200 in 6.5–7.4 s, 3–4 agent turns.
- Bedrock unreachable (a region that does not exist): `503 agent_unavailable` in 0.2 s, traced as an error.
- Bedrock too slow (budget cut to 1.5 s): `504 agent_timeout` at 1.6 s, traced as an error.
- Langfuse: the trace has the parse chain, 5 generations with tokens and cost, and a tool observation per call.

## After review (fresh chat)
- A tool outage gave 200 with no picks ("Nothing fits"); now 503 `agent_unavailable` when no recommendation could be fetched.
- The budget now covers loading the ratings and the tools: a turn's tools stop waiting when only the answer's reserve is left; parsing gets at most 5 s. If the answer does not come, the 3 best matches found are given with a plain reason (trace warning).
- Claude's constraints and picks are checked leniently (bad values left out); a `max_tokens` stop is no answer.
- The last answer is kept per user and forgotten on sign-out.
- Nits: unexpected tool errors are reported to Claude instead of a 500; a recommender 422 is reported as refused input; at most 8 tool calls a turn; one prompt line clarified; no double period after "Looking for"; the tests check tool spans sit inside the trace.

Later: production traces showed wasted turns and missing filters; see [agent-quality.md](agent-quality.md), which replaced `explain_match` with `based_on` in `get_recommendations`.

## AI styling (after trying it)
- One mark for what AI does for the user: the sparkle, in lilac (`--ai`; yellow stays for match % and stars).
- The menu says "Ask AI" with the sparkle; the Ask button has one, which pulses while asking (not with reduced motion).
- Each pick's reason sits under a "Why it's for you" heading, so it is not taken for the movie's description. A line above the form says the AI picks from unrated movies based on your ratings.
- "Why you'll like it" on For you and movie pages is lilac too, so the mark means the same everywhere.
