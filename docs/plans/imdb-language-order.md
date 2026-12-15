# Main language first, in IMDb's order, and the agent filters on it

Branch `feat/imdb-language-order`. Follows `spoken-languages.md`. Part of 9 (polish).

## Why

The movie page lists TMDB's spoken languages in TMDB's order, which has no main language:
Parasite shows "English, German, Korean". OMDB's `Language` field is IMDb's list, main
language first, and was right for every movie checked:

| Movie | OMDB `Language` | TMDB (shown now) |
|---|---|---|
| Parasite | Korean, English | en, de, ko |
| Léon | English, Italian, French | en, fr, it |
| Life Is Beautiful | Italian, German, English | (none) |
| Inglourious Basterds | English, German, French, Italian | de, en, fr, it |
| Amélie | French, Russian, English | fr, ru |

We already call OMDB once per movie for the IMDb and Metacritic scores.

The same list fixes the agent. Its `languages` filter uses TMDB's `original_language`, which
follows the production: "French movies" can return Léon, which is in English and set in New
York. IMDb's first language is the main one (Léon: English; Amélie: French), so the filter
uses it.

## Changes

- **Catalog model and migration:** a nullable `imdb_languages text[]`: OMDB's language names
  in its order ("Korean"). `NULL` means not fetched yet; `[]` means OMDB has none ("N/A") or
  does not have the movie. Additive.
- **Main language:** a nullable `main_language` (ISO 639-1), the code of the first IMDb
  language, set when the names are stored. The names become codes through a fixed table in
  `catalog/language_codes.py`, made once from TMDB's language list (the codes `original_language`
  uses), plus the names IMDb writes differently ("Mandarin": `zh`, "Dutch": `nl`, "Catalan": `ca`). An
  unknown name gives `NULL`.
- **OMDB job** (`jobs/omdb-enricher`): `parse_scores` also reads `Language`: split on commas,
  trimmed, "N/A", "None" and empty parts left out. It is sent with the scores.
- **Catalog OMDB endpoints:**
  - `PUT /omdb/scores/{id}` accepts an optional `languages` list (names, at most 20, each
    at most 40 characters) and stores it. Left out by an old job: the column is not touched.
  - `POST /omdb/reservations` also offers movies already fetched whose `imdb_languages` is
    `NULL`, most voted first, within the same daily limit. So the movies fetched before are
    fetched again, once, and their scores are refreshed on the way.
- **API:** `MovieDetail` gains `imdb_languages: list[str]` (names, main first; `[]` until
  known). `spoken_languages` stays. Contract updated.
- **Movie page:** shows `imdb_languages` when there are any, otherwise the TMDB spoken
  languages as now. Same "Language"/"Languages" row.
- **Agent filter:** catalog `GET /movies/ids?languages=` matches the main language, and
  `original_language` when the main language is unknown (not fetched yet, OMDB has none, or a
  name the table does not know), so it is never worse than today. The parse prompt and the tool
  say "main language" instead of "original language"; "from Japan" still means Japanese.
- **Spec:** the movie table, and the OMDB job's description.

## The catch: OMDB's daily limit

The key allows 1,000 calls a day, so the 5,000 movies take about 5 days, the most voted first
(Parasite and Léon on day one). Until a movie is refetched it shows the TMDB list and the filter uses its original language. No backfill
command and no production step: the hourly Lambda does it once it is deployed.

The local stack uses the same OMDB key as production, so locally I only run the job for one
batch (20 calls), not the whole catalog.

## Tests (first, OMDB mocked)

- Job: `Language` parsed in order; "N/A", missing, empty parts; sent with the scores.
- Catalog: the table maps "French" to `fr` and "Mandarin" to `zh`; the store endpoint saves
  the names and the main language (`NULL` for an unknown first name), keeps the column when `languages` is left out,
  rejects oversized lists; reservations offer a fetched movie with no `imdb_languages` and not
  one that has `[]`; the daily limit still holds; `GET /movies/{id}` returns `[]` for `NULL`; the `languages` filter uses the main language
  (Léon-like movie not French) and falls back to `original_language`.
- ai: the prompt asks for main languages.
- Web: IMDb order when known ("Korean, English"), the TMDB list otherwise, no row when both
  are empty.

## Release order

`release.sh` updates the Lambda before the services. For a few minutes the new job may send
`languages` to the old catalog, which ignores it; those movies stay `NULL` and are fetched again
later. A handful of calls at most.

Never run an older job against this catalog for long (for example by rolling back only the
Lambda): it sends no `languages`, so the movies it stores stay `NULL` and are handed out again
every hour, using up the day's OMDB calls. Roll back the Lambda and the services together.

## After review

- The seed clears `imdb_languages` and `main_language` with the scores when TMDB corrects a
  movie's IMDb id: they belonged to the old id.
- More IMDb names in the table: Dutch, Catalan, Khmer, Scottish and Irish Gaelic, Haitian
  Creole, Greenlandic, Kirghiz.

## Checked locally

On a copy of the 5,000 movies, with the day's OMDB count set so the real job could make only
20 calls, on 20 chosen movies:
- Léon: main language `en` (original `fr`); every other one matched its original language.
  Parasite "Korean, English", Léon "English, Italian, French" on the page; a movie with no IMDb
  list falls back to the TMDB one.
- `GET /movies/ids?languages=fr` returns Amélie and not Léon; `en` returns Léon.
- The job stopped at the daily limit (980) after its 20 calls.
