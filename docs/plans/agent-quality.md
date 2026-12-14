# Agent quality: fewer wasted turns, filters that exist, movie language

Branch `feat/agent-quality`. Part of 9 (polish).

## Why

Production traces (10 asks, 9–13 December) show no time-outs: the slowest took 7.6 s of the 13 s
budget. The weak answers come from turns and filters:

- **Out of turns.** Two asks reached the 6-turn cap. "a philosophical movie … japanese" spent 4
  turns on `get_recommendations` and was made to answer before any `explain_match`, so its
  reasons describe the plot instead of the user's ratings. "sci fi lighthearted, over 2 hours"
  repeated one call and explained one movie 3 times.
- **Filters that do not exist.** Claude asked for `min_runtime: 120`; it is not a field, so it
  was dropped without a word. There is no language filter, so "japanese" was lost and the
  answer has a Korean movie. Claude tried `like` as a stand-in.
- **"Best french movies"** was refused as not about movies.

## Changes

### 1. The reason's grounding comes with the recommendations
- Recommender `POST /recommendations/{user_id}/rank` gains `based_on` (default 0, at most 5). With
  it, each item carries the user's rated movies most like it (`[{tmdb_id, stars,
  similarity}]`), worked out in one matrix product for the whole list. The rule for which rated
  movies are shown is moved out of `neighbours` into one function both use, so "Why you'll like
  it" and the agent agree.
- `get_recommendations` asks with `based_on=3` and shows each movie's `based_on` with titles
  (one `catalog.summaries` call for all of them).
- `explain_match` is removed. The prompt's steps become: search and taste, recommend, answer.
  A usual ask takes 3 turns instead of 4, and a forced answer always has grounding to cite.

### 2. No circling
- A tool call made before with the same arguments is not run again: its result says "Same call
  as before: see its result above."
- The prompt says: do not repeat a call; never use `like` in place of a filter that is missing;
  if the request asks for something no filter covers, say so in a reason instead of guessing.
- `MAX_TURNS` 6 → 8. A turn takes about 0.8 s, and the time budget still forces the answer.

### 3. Unknown filters are errors; `min_runtime` is added
- The tool models forbid unknown fields (`extra="forbid"`): Claude gets "min_runtime is not a
  filter" and can retry, instead of a silently wider search.
- `min_runtime` in catalog `GET /movies/ids`, in `Constraints` ("over 2 h": 120) and in
  `get_recommendations`.

### 4. "Not about movies" only when it is not
- The parse prompt: `off_topic` only when the request is not about films at all; a request
  that names a genre, a country, a language, a person or a "best of" is about movies.
- Fixed-prompt tests for "Best french movies" and "Reverse a linked list in python".

### 5. Movie language
- **Catalog:** a nullable `original_language` column (ISO 639-1, from TMDB's
  `original_language`), a migration, `to_row` stores it, `MovieDetail` returns it, and
  `GET /movies/ids` gains `languages` (any of).
- **Filling it for the stored movies:** the seed treats a movie without a language as not yet
  fetched, so `docker compose run --rm seed` fills it in (about 5,000 TMDB calls, a few
  minutes). Production gets the same with a small command that needs no MovieLens file,
  `python -m catalog.languages`, which fetches only the movies with no language. Run on EC2
  through SSM, **only after you approve it here**.
- **Agent:** `languages` in `Constraints` ("japanese": `ja`, "French": `fr`; validated as two
  lower-case letters) and in `get_recommendations`.
- **Movie page:** a "Language" row under Director and Cast, the name from the code with the
  browser's `Intl.DisplayNames` (e.g. "Japanese"). Left out when unknown.

## Tests (first)
- Catalog: `min_runtime` and `languages` filters; `to_row` keeps the language; the seed refetches
  a movie with no language; `catalog.languages` fetches only those; TMDB down.
- Recommender: `rank` with `based_on` gives the same rated movies as `neighbours` for each item;
  0 gives none.
- ai: unknown argument → error result; a repeated call is not run twice; `get_recommendations`
  passes `based_on`, `min_runtime` and `languages`; fixed prompts for "japanese … philosophical"
  (filter `languages: ["ja"]`, no `like`), "over 2 hours" (`min_runtime: 120`) and
  "Best french movies" (answered, `languages: ["fr"]`).
- Web: the Language row, and none when it is unknown.

## Docs
Contracts for catalog, recommender and ai; spec (agent tools, the catalog's movie fields,
filters); `docs/plans/agent.md` points here.

## Check
Locally: the five requests above, with the traces read in Langfuse (turns, calls, reasons
naming rated movies). After the merge: the language command on EC2 (with your approval), then
the same requests on the site.

## Found while checking
- **The real cause of the repeated `get_recommendations`:** `run_all` set the time left to 0
  once the first call of a turn answered. `get_taste_profile` (0.02 s) ran beside
  `get_recommendations` (0.12 s), so the second was reported to Claude as "Timed out" and
  Claude asked again the next turn. Now every call of a turn shares one deadline. A repeat
  within one turn is also run once.
- Locally, after the fix: the Japanese, "over 2 hours", "Best french movies" and "like
  Arrival but lighter" requests take 2 turns and 5–8 s, each tool called once; the picks pass
  the filters, and "Reverse a linked list in python" is still refused.
