# Plan: open the movie page from Rate

Branch: `feat/rate-movie-link`. UI only (`web/`), no API or contract change.

## Goal
On Rate, the user can open the movie's page (`/movies/<tmdb_id>`) to read more before answering, and come back to the same movie.

## How Rate works today (what this builds on)
- Rate shows one movie at a time (`RateCardShown` in `web/src/account/RatePage.tsx`), not a grid.
- The next movie is not stored in the page: it is asked for again from the user's answers (`GET /recommendations/{user}/to-rate`, or the popular fallback). The same answers give the same next movie, so coming back to Rate shows the same movie. If the user rated it or added it to the watchlist on the movie page, Rate moves on to the next one, which is right: it is answered.
- What would be lost: Undo's history. It lives in the page's state, so leaving Rate clears it.

## Choices (to agree)
1. **What is clickable:** the poster and the title, both links to the movie page. The poster link is skipped by Tab and hidden from screen readers (it repeats the title). The title link is skipped by Tab too, so "More about it" is the one Tab stop per movie (changed after review: there were two). Plus a small visible "More about it →" link under the facts, since a huge heading does not look clickable, especially on a phone.
2. **Same tab or new tab:** same tab. A new tab works badly on phones, and its ratings would not show in the Rate tab until a reload.
3. **Getting back:** the browser's Back, and a "← Back to rating" button at the top of the movie page when it was opened from Rate (passed in the router's state, so a shared link does not show it). Both go back in history, so Rate shows the same movie.
4. **Undo after coming back:** keep this visit's Undo history, so Undo still works after a look at the movie page. Changed after review: it is saved in the router state of Rate's own history entry (not `sessionStorage`), so only going back to that entry restores it. Alternative: accept that Undo starts empty again (no extra code).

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

## Agreed
All four choices as proposed: poster, title and "More about it →"; same tab; "← Back to rating" plus the browser's Back; Undo kept.

## Checked locally
- `web/`: lint, `tsc`, 108 Vitest tests and `npm run build` pass. `scripts/e2e.sh` passes (main flow, phone, ai down).
- On the test stack (fake sign-in), desktop and phone size: answered a movie, opened the next one's page from its poster, "Back to rating" showed the same movie with Undo, and Undo brought back the answered one.
- Failure: with catalog stopped, the movie page says it could not be loaded and still shows "Back to rating".
- Found and fixed while checking: "More about it" lost its space as a flex box (now inline-block), and the no-poster placeholder's title was underlined by the new link.

## Review fixes
The review found that Undo was saved in `sessionStorage` and only cleared when Rate opened again, so an old Undo history came back on a later visit (for example Browse, then Rate). Fixed:
- The visit (`userId`, history, the movie brought back by Undo) is saved with `navigate(".", { replace: true, state })` in Rate's own history entry as the link is clicked. Only Back to that entry restores it; Rate opened from the menu is a new entry, without it. It is checked before use: anything broken, or another user's, is ignored.
- A Ctrl/Cmd/Shift/Alt-click or a middle click (new tab or window) saves nothing. While an answer or undo is saving, a click on the link is ignored (click again a moment later), so the saved history is complete.
- "More about it" is read as "More about it: <title>", starting with the words on screen (WCAG 2.5.3).
- One Tab stop per movie, and the title's hover underline only where there is a real hover.
- Tests for all of these, and for a movie brought back by Undo and then rated on its page.
- Known and accepted: if an answer was changed on the movie page, Undo removes the answer as it is now (for example a new rating). In the normal flow this only concerns the movie Undo just brought back.

## Second review
- Rate cleared nothing after reading the saved visit, so after an Undo, Browse and the browser's Back, the undone answer was offered again. Now Rate clears it from its history entry once read (`navigate(".", { replace: true, state: null })`). The cost: reloading Rate starts without Undo.
