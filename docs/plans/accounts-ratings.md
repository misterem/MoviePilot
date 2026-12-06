# Plan: Accounts and ratings (roadmap feature 3)

**Goal:** sign in with Google, rate movies 1–5, change or remove a rating, keep a watchlist and store "haven't seen" answers. A rating is saved even when the recommender is down.

**Out:** the recommender, match %, adaptive onboarding, AI features, any AWS resource.

## Choices

| Choice | Chosen | Alternatives |
|---|---|---|
| Where the browser keeps our JWT | HttpOnly `SameSite=Lax` cookie on `/api`; every service receives it on the one origin | `localStorage` (a script injected into the page could read it) |
| Lifetime and signing | 7 days, no refresh; HS256 with `JWT_SECRET`, so other services can check it later | Short token plus refresh (more code); a key pair (more setup) |
| Sign-out | Deletes the cookie. A copied token stays valid until it expires | Server-side sessions (can revoke, but a lookup on every request) |
| Google token check | PyJWT against Google's published keys, cached; Google unreachable is a 503 | `google-auth` (also needs `requests`, no timeout by default) |
| "Haven't seen" | Own table `not_seen` | Empty stars in `ratings` (every reader must filter them out) |
| Answers that conflict | A rating clears "haven't seen" and the watchlist entry; "haven't seen" on a rated movie is a 409 | Keep both (contradictory data) |
| Internal calls | Shared secret `INTERNAL_SECRET`, as for the OMDB job; user endpoints are under `/me` | Block paths in Caddy (CI does not test Caddy) |
| Recompute | Rating committed first, then `POST /profiles/{user}/recompute` with all ratings, 2 s limit; any failure is logged and the rating still succeeds | No call until feature 4 (failure path untested) |

- **Account:** keyed on Google's `sub`, as Google recommends; email and name are updated at each sign-in.
- **Movie ids** are not checked against catalog, so ratings do not depend on it.
- **Client id:** the UI reads it from `GET /auth/config`; only the client id is needed, no client secret.
- **Screens:** sign-in and sign-out in the header; stars and "Want to watch" on the movie page; Rate (most popular movies not yet answered, until feature 4 chooses them); For you shows progress to 10 ratings; My movies (watchlist and ratings, behind the user's name) needs a new `ids` filter on catalog's `GET /movies`.

## Steps
1. users-ratings: tables, sign-in, JWT, `/me`, tests first with a fake Google verifier.
2. Ratings, watchlist, "haven't seen", recompute call.
3. Catalog `ids` filter.
4. UI: header, movie page, Rate, For you, My movies.
5. Contracts, spec, roadmap, README, `.env.example`.
6. Run it: restart keeps data, recommender stopped, bad Google token, sign-out.
