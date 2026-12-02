# Plan: Catalog (roadmap feature 2)

**Goal:** seeded movies can be browsed, searched and opened on a movie page; OMDB scores fill in within the daily limit.

**Out:** Google sign-in, ratings, the recommender, AI features, embeddings, any AWS resource.

## Choices

| Choice | Chosen | Alternatives |
|---|---|---|
| What counts as popular | TMDB vote count, kept only if in MovieLens 32M (ends October 2023) | MovieLens rating count (more data for feature 8, but older movies) |
| TMDB refresh | Re-run the seed; the site reads only our database | Refresh when a page opens (fresher, but slower and more ways to fail) |
| OMDB job | Own package that uses catalog over HTTP, so feature 5 wraps it as a Lambda | Command inside catalog (rewritten for the Lambda) |
| Search | Postgres text match on an column without accents or punctuation | Fuzzy search (needs a database extension) |

- **Daily limit:** catalog reserves each OMDB call before it is made, up to 980 of OMDB's 1,000 per UTC day, so neither a crash nor a run that crosses midnight exceeds it. The job also stops when OMDB says the limit is reached.
- **Job endpoints** need a shared secret, because Caddy forwards every path.
- **Design:** plum background, condensed movie-poster titles. Anything personal to the user is yellow; everyone else's scores are plain. Match % is a ticket stub (feature 4).

## Steps
1. Catalog tables and movie API, tests first.
2. Seed command.
3. OMDB endpoints and job.
4. Browse and Movie page. Status moves to the footer.
5. Contract, spec, roadmap, README.
6. Run it and test failures: OMDB key wrong, job stopped and resumed, catalog stopped.
