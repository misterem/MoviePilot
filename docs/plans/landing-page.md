# Plan: landing page for signed-out visitors

**Status:** approved 2026-12-15.

**Why:** a signed-out visitor opening the site sees an empty "For you" page: a heading, one sentence and a Google button. It never says what MoviePilot does, shows no posters, match % or AI, and Ask AI and Rate look the same. When the API is down (EC2 stopped, the UI still served by CloudFront), the home page says "Your account could not be loaded" and looks broken.

**Out:** backend and API changes (none needed), the signed-in pages, the signed-out Ask and Rate pages (they keep their sign-in prompt), `presentation/`.

**Branch:** `feat/landing-page`, from an up-to-date `main`.

## Design (agreed: mockup D)

Signed out, `/` shows the landing page instead of the empty "For you".

- **Hero, left:** the headline "Know how much you'll like a movie before you press play." (title font, large), then: "Rate ten movies you've seen. MoviePilot puts your own match % on all 5,000 others, and says why you'll like the best ones. Then ask for tonight's movie in your own words:"
- **Ask bar:** the lilac bar with the sparkle, labelled "Ask AI". It types an example request letter by letter, holds it, erases it, and types the next one:
  - something like Arrival but lighter, under 2h
  - a feel-good movie for a rainy Sunday
  - a heist movie my parents would enjoy
  - animated, but not just for kids
  - a short thriller I can finish before midnight
- **Call to action:** one large "Sign in with Google" button (Google's own, as in the header).
- **Hero, right:** the ticket fan: Paddington 2, Arrival (front, larger) and Whiplash, each with a yellow match ticket (91%, 96%, 64%). The numbers are illustrative, with no caption (your call).
- **How it works:** four numbered steps, a real sequence: Rate ten movies → Get your match % → See why (lilac, AI) → Ask for tonight (lilac, AI).
- **Popular now:** eight posters from the catalog, each opening its movie page, and "Browse all 5,000". Signed-out visitors can already browse and open movie pages; this row points them there.
- **Phone (375 px):** headline, fan, text, Ask bar, sign-in, steps in two columns, the poster row scrolls sideways.
- Removed from the mockup at your request: "Free. Takes about two minutes.", "Example matches…", "once you've rated ten".

## Behaviour

| Situation | `/` shows |
|---|---|
| Signed out | The landing page |
| Signed in | "For you", as today |
| Account still loading | The landing page, unless this browser was signed in last time (remembered in `localStorage`): then "For you" loading, as today. So a visitor never waits on a slow or stopped API, and a signed-in user sees no flash of the landing page |
| users-ratings down / EC2 stopped | The landing page, with "Sign-in is unavailable right now." and Try again in place of the sign-in button |
| Catalog down or slow | The hero, fan and steps are unaffected (they need no API). Popular now shows grey poster shapes while loading and is left out if it fails |

- The fan's three movies are a small constant (TMDB id, title, poster path) copied from the catalog, so the hero needs no API call. Posters come from TMDB's image server; a poster that does not load shows its title on a plum card (the existing `Poster`).
- **Ask bar:** a link to `/ask` (which asks the visitor to sign in), so clicking it does something real. Screen readers hear one link, "Ask AI: ask for a movie in your own words", and not the typing.
- **Motion:** with "reduce motion" on, the bar shows the first request, still. The typing stops when the page is hidden or left (timers cleared on unmount).
- **Nav:** signed out, the first item reads "Home" instead of "For you".
- **Page title:** "MoviePilot" on the landing page.

## Files
| File | Change |
|---|---|
| `web/src/landing/LandingPage.tsx` | New: hero, fan, steps, Popular now |
| `web/src/landing/AskTyper.tsx` | New: the typing Ask bar |
| `web/src/landing/useShowsLanding.ts` | New: whether home is the landing page (used by the home page and the nav) |
| `web/src/landing/landing.test.tsx` | New: Vitest |
| `web/src/account/AccountProvider.tsx` | Remembers whether this browser was signed in (`wasSignedIn`) |
| `web/src/account/GoogleButton.tsx` | `wide`: a wider button for the landing page |
| `web/src/account/ForYouPage.tsx` | Signed out or unavailable → `LandingPage` |
| `web/src/App.tsx` | Nav label "Home" when signed out |
| `web/src/index.css` | Landing styles |
| `e2e/tests/landing.spec.ts` | Signed out, `/` is the landing page with Popular now; signed in, "For you" |
| `docs/spec.md` | User flow: what a signed-out visitor sees |

## Tests
- **Vitest:** signed out → headline, sign-in button, Ask link to `/ask`, the three fan posters; signed in → "For you"; users-ratings down → landing page, not an error; catalog fails → no Popular now, rest intact; the typer types, holds, erases and moves on (fake timers); reduced motion → first request, still.
- **End-to-end:** the existing tests stay green, plus the signed-out check above.
- **By hand**, at desktop width and 375 px, on a separate local stack (not port 8080): normal, slow network, catalog down, all services down.

## Also seen (not in this PR unless you say so)
- On a movie page, the header's Google button was drawn twice, stacked. To investigate separately.
- The presentation's screenshots of the signed-out page will need retaking after the merge.
