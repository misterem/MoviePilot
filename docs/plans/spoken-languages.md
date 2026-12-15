# Spoken languages on the movie page

Branch `feat/spoken-languages`. Part of 9 (polish).

## Why

The movie page shows TMDB's `original_language` as "Language". TMDB sets it from the
production company, not from what is spoken: *Léon: The Professional* (TMDB 101), a French
production shot in English, shows "Language: French".

TMDB's `spoken_languages` lists the languages spoken in the film, but it has no main language
and its order means nothing:

| Movie | original_language | spoken_languages |
|---|---|---|
| Léon | fr | en, fr, it |
| Parasite | ko | en, de, ko |
| Inglourious Basterds | en | de, en, fr, it |
| Pulp Fiction | en | en, es, fr |
| Life Is Beautiful | it | (none) |

So the page shows the spoken languages, and the agent's "French movies" filter keeps using
`original_language`. With spoken languages it would also return Pulp Fiction and Inglourious
Basterds.

## Changes

- **Catalog model and migration:** a nullable `spoken_languages text[]` column (ISO 639-1
  codes, in TMDB's order). `NULL` means not fetched yet; `[]` means TMDB lists none. The
  migration only adds the column. `original_language` stays.
- **Seed:** `to_row` stores `spoken_languages` (codes that are two lower-case letters; TMDB
  uses `xx` for "no language", which is left out). A stored movie whose `spoken_languages` is
  `NULL` is fetched again, like a movie with no `original_language` before.
- **Backfill command:** `python -m catalog.languages` (it exists, from the agent-quality
  change) fetches the movies with either language missing. It already saves 50 at a time, so
  if TMDB fails it stops and the next run continues. TMDB's 429 (rate limit) and 5xx are retried
  with a pause by the existing client. About 5,000 calls, a few minutes. A refetch also refreshes
  the movie's other TMDB fields and keeps its OMDB scores, as the seed does.
- **API:** `MovieDetail` gains `spoken_languages: list[str]`, `[]` when unknown. The
  `original_language` field and the `languages` filter on `GET /movies/ids` are unchanged.
  `contracts/openapi/catalog.json` updated.
- **Movie page:** the "Language" row now shows the spoken languages by name, in TMDB's order:
  "Languages: English, French, Italian" (the label is "Language" when there is one). The row is
  left out when the list is empty. The page no longer shows `original_language`.
- **Agent:** no change. Its filter description already says "original languages".
- **Spec:** the movie table gets `spoken_languages`.

## Tests (first, TMDB mocked)

- Catalog: `to_row` keeps `spoken_languages` and leaves out `xx` and malformed codes, and gives
  `[]` when TMDB has none; the seed and `catalog.languages` refetch a movie with no
  `spoken_languages`, and not one that has `[]`; TMDB down stops the command with "Run it again
  to continue" and keeps the batches already saved; `GET /movies/{id}` returns the list, and `[]`
  for `NULL`.
- Web: "Languages: English, French, Italian", "Language: English" for one, no row for `[]`.
- e2e: the movie page fixture gets `spoken_languages`.

## Check locally

Own compose project on another port (not 8080). Migrate, run `catalog.languages` against TMDB,
open Léon (English, French, Italian), Parasite, and Life Is Beautiful (no row). Failure case: run
the command with TMDB unreachable, then again with it back, and see it continue.

## Production (each step with your OK)

The deploy runs the migration when the catalog starts. Then, as with the original language,
run the command once on EC2 through SSM, in the catalog image with the production `.env` (it
has `TMDB_API_KEY`):
`docker compose run --rm seed python -m catalog.languages`. Then open Léon on the site.

## Checked locally

- A copy of the 5,000 local movies, on a separate compose project. With TMDB unreachable the
  command stopped after its retries ("Run it again to continue") and saved nothing. A real run
  stopped after 150 movies was run again and fetched only the 4,850 left, in about 4 minutes.
  All 5,000 now have spoken languages; 30 have none.
- Léon: "Languages: English, French, Italian". Spirited Away: "Language: Japanese". Life Is
  Beautiful (TMDB lists none): no row.
