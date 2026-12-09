# Plan: mobile polish (roadmap feature 9, second PR)

**Status:** approved 2026-12-09.

**Why:** a friend used the site on a phone. Four complaints: on Rate the buttons are off-screen, so every answer needs a scroll; "Want to watch" is unclear (where does it go, how is it different from "Haven't seen"); nobody finds the profile behind their name; the Ask box hides the start of a long request.

**Out:** new features, API changes (the API already says `watchlist`), desktop redesign.

**Branch:** `feat/mobile-polish`, from `main` after PR #18 is merged (it touches the same UI files).

## Changes

| # | Problem | Fix (agreed) |
|---|---|---|
| 1 | Rate on a phone: poster, title and plot fill the screen; stars and buttons are below | On phones (≤ 640 px), the stars, Haven't seen and Add to watchlist sit in a bar fixed to the bottom of the screen (with the iPhone's safe-area inset), and the page gets bottom padding so nothing hides behind it. The poster gets smaller, beside the title. The next movie starts at the top of the page. Desktop unchanged |
| 2 | "Want to watch" is unclear | Renamed everywhere in the UI (movie page, Rate, For you top pick, Ask picks): **Add to watchlist**, and **On your watchlist ✓** once added (still a toggle). My movies: the section is **Watchlist**. On Rate, one quiet line under the buttons: "Haven't seen: skip it. Watchlist: skip it and save it for later." Spec text follows |
| 3 | The profile is hidden behind the user's name | The four main links stay visible. The name and Sign out become one account button (initial in a circle; the name too on wider screens) that opens a small menu: **My movies**, "ratings and watchlist", and **Sign out**. A plain disclosure (button + list), keyboard friendly; closes on Escape, a click outside, or moving to another page |
| 4 | The Ask box is one line, so a long request scrolls out of sight | A text box that grows with the request, up to about 4 lines, then scrolls. Enter sends (`enterKeyHint="send"`); line breaks are not kept (200 characters max) |
| 5 | A mis-tap on Rate cannot be taken back (asked for after the first four) | A **↶ Undo** link above the poster, on the left, once something was answered on this visit. Each press takes back the newest answer of the visit (rating, haven't seen, or watchlist, through the existing DELETE endpoints) and shows that movie again, even if the feed would now pick another. Forgotten on leaving the page; answers from earlier visits are not undone here. If it cannot be saved: "That was not undone. Try again." Screen readers hear "Undo your answer for <title>" |

Colours: no new ones; the account initial uses the existing neutral tokens (yellow stays for personal match and stars, lilac for AI).

## Tests
- Vitest first: the new labels and the toggle state; the account menu opens, links to My movies, signs out, closes on Escape; Enter in the Ask box sends and the box grows (height follows the content).
- Playwright main flow still passes (its selectors do not use the old labels). It adds one check on a phone-sized page: on Rate, the stars and both buttons are on screen without scrolling.
- By hand at 375 px and desktop in the browser: Rate, a movie page, For you, Ask with a long request, the account menu.

## Order of work
1. Rename to watchlist (UI, tests, spec).
2. Ask box.
3. Account menu.
4. Rate bar on phones, with the Playwright phone check.
5. Check by hand on both sizes; PR; review in a fresh chat.

## Checked
- Vitest: 83 tests, lint and types pass. `scripts/e2e.sh`: main flow, the new phone check and ai down all pass; the stack is removed after.
- By hand on the local stack, 375 px: Rate fits one screen with the bar at the bottom ("Seen it? Rate it." is left out there; the stars keep their "Your rating" label); the account menu opens under the initial; a 4-line Ask request shows in full. 1280 px: Rate as before, the account button shows the initial and the name.
- Undo: Vitest covers going back two answers (watchlist, then a rating, each movie shown again even when the feed has nothing else) and a failed undo. By hand at 375 px: Haven't seen, then Undo brought the movie back and removed the answer.
- Found while checking: the Ask box needed its own top and bottom padding and the border in its height, or the first line was cut off.

## After review
- Undo and an answer could overlap (tap Undo, then answer before it was saved), which put the undo list out of step. Now one answer or undo is saved at a time: while one is saving, the stars, the buttons and Undo wait. Undo removes exactly the answer it took back.
- Choosing My movies in the account menu while already on My movies now closes the menu (so does Sign out).
- The Ask test now checks that the box takes the height of its text.
- The phone check no longer tests "the next movie starts at the top": it could not fail. In a real browser the page is shorter than the screen while the next movie loads, so it is back at the top either way (checked by removing the scroll in the code: the test still passed). The scroll stays as a guard for tall pages; Vitest checks it is asked for.
