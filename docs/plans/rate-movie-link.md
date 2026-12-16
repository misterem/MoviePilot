# Plan: open the movie page from Rate

Branch: `feat/rate-movie-link`. UI only (`web/`), no API or contract change.

## Goal
On Rate, the user can open the movie's page (`/movies/<tmdb_id>`) to read more before answering, and come back to the same movie.

## How Rate works today (what this builds on)
- Rate shows one movie at a time (`RateCardShown` in `web/src/account/RatePage.tsx`), not a grid.
- The next movie is not stored in the page: it is asked for again from the user's answers (`GET /recommendations/{user}/to-rate`, or the popular fallback). The same answers give the same next movie, so coming back to Rate shows the same movie. If the user rated it or added it to the watchlist on the movie page, Rate moves on to the next one, which is right: it is answered.
- What would be lost: Undo's history. It lives in the page's state, so leaving Rate clears it.

## Choices (to agree)
1. **What is clickable:** the poster and the title, both links to the movie page. The poster link is skipped by Tab and hidden from screen readers (it repeats the title), so there is one stop per movie. Plus a small visible "More about it →" link under the facts, since a huge heading does not look clickable, especially on a phone.
2. **Same tab or new tab:** same tab. A new tab works badly on phones, and its ratings would not show in the Rate tab until a reload.
3. **Getting back:** the browser's Back, and a "← Back to rating" link at the top of the movie page when it was opened from Rate (passed in the router's state, so a shared link does not show it). Both go back in history, so Rate shows the same movie.
4. **Undo after coming back:** keep this visit's Undo history in `sessionStorage` (per tab, gone when the tab closes), so Undo still works after a look at the movie page. Alternative: accept that Undo starts empty again (no extra code).

## Controls
The stars and buttons stay outside the links (they are siblings, not inside), so they cannot open the movie page. The links are normal `<Link>`s: Enter, middle-click and long-press work as usual.

## Tests (Vitest, `account.test.tsx`)
- The title link on Rate points at `/movies/<id>`; clicking it opens the movie page with "Back to rating"; going back shows the same movie.
- Clicking a star or "Haven't seen it" answers and does not navigate.
- The movie page opened directly shows no "Back to rating".
- Undo still works after visiting the movie page and coming back (if 4 is kept).
- Failure case: the movie page fails to load; "Back to rating" is still there and returns to Rate.

## Check
Lint, `tsc`, tests and `npm run build` in `web/`; in the running app on 8080, on desktop and phone size, including the catalog down on the movie page.

## Docs
`docs/spec.md`: one line in the onboarding flow (each movie links to its page; back returns to the same movie).
