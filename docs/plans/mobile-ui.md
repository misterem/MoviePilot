# Plan: Mobile UI fixes

**Goal:** fix four problems found on a phone on the deployed site. Branch `fix/mobile-ui`, UI only (`web/`).

**Out:** deployment files (the blank page is not caused by them), new screens, other UI changes.

## 1. Pages go blank after navigating

**Cause (found locally, not only in production):** `App.tsx` scrolls to the top on every page change with
`useEffect(() => window.scrollTo(0, 0), [pathname])`. The arrow function returns what `scrollTo` returns. Newer
browsers (seen in Chrome 156) make `scrollTo` return a Promise. React treats an effect's return value as its
cleanup, so on the next page change it calls the Promise as a function, gets `TypeError: l is not a function`, and
unmounts the whole app. Only the body background is left. A refresh renders the new page from scratch, which is why
it then works. It depends on the browser version, not on the screen size, Caddy, HTTPS or caching. The tests did not
catch it because they replace `scrollTo` with a function that returns nothing.

**Fix:** a block body, `useEffect(() => { window.scrollTo(0, 0); }, [pathname])`.
**Test first:** a test where `scrollTo` returns a Promise, as in those browsers, navigates between two pages and
checks that the second page shows. It fails today.

## 2. Stars do not fit on a phone

The large stars on the Rate page are 5 × 4.75rem = 380px wide; a phone has about 335px. They wrap onto two rows.

**Fix:** the stars never wrap. Each star shrinks to a fifth of the row when the row is narrower than 5 stars, and
keeps today's size on wider screens. The stars still touch (no gap), so the hover preview does not blink.

## 3. Tapping a star shows the rating

Today a tap starts saving, and while saving the preview is off and the stars are grey. On the Rate page the next
movie then replaces the card, so the user never sees the stars they gave.

**Fix:**
- `Stars` remembers the star that was tapped and shows it and the ones before it in gold while the rating is
  saved. If saving fails, the stars go back to the saved rating.
- The hover preview applies only to devices that can hover (`@media (hover: hover)`). On a phone a tap leaves a
  "sticky" hover behind, which could show a preview on the next card.
- **Decided:** no pause on the Rate page. The next movie comes as soon as the rating is saved; the gold shows while
  the request is in flight.

**Test first:** clicking the third star while the save is pending shows three stars on (`star-on`), and none after a
failed save.

## 4. Navigation at the top on a phone

Today the phone layout fixes the nav bar to the bottom of the screen.

**Fix:** on a phone the header has two rows: the wordmark and the account on the first, the four nav links on the
second, spread across the width with the active one underlined in gold as on desktop. The bottom padding that made
room for the bottom bar goes.

- **Decided:** not sticky. The header scrolls away with the page, as on desktop.

## Checks

- `npm run lint && npm test && npm run build` in `web/`.
- In the browser at 375px wide and on desktop: navigate between all pages, rate on the Rate page and on a movie page.
- You check it on your phone on the same Wi-Fi: `npm run dev -- --host` in `web/` (it uses the running compose
  stack for the API) and open the address it prints. Then on the site after merging.
