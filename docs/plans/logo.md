# Plan: logo and favicon

**Status:** approved 2026-12-14.

**Why:** the site had a plain-text wordmark and no favicon, so the browser tab showed a blank icon. The review with course staff and the slides need a logo.

**Out:** a web manifest (the app has none), any change to colours other than the logo, `infra/`.

**Branch:** `feat/logo`, from `main`.

## Design (agreed)

Five concepts were compared side by side (ticket, navigation arrow, lens, P monogram, M monogram), then a streaming-style one. The pick:

- **Wordmark:** MOVIEPILOT in Sofia Sans Extra Condensed, weight 800 (the site's title font). The tops of the letters line up and the bottoms curve down towards the ends, so the baseline is arched. Yellow (`--bulb`). The header shows the wordmark only.
- **Mark (favicon):** one ribbon folded into an M: yellow diagonals over darker amber stems, a shadow where they cross, and a curved base. No background square.
- **Colour:** yellow, by choice. Yellow now means the brand as well as personal things (match %, your stars); lilac stays for AI.

## Files

| File | Use |
|---|---|
| `web/src/Wordmark.tsx` | The header logo: one SVG path, drawn in the current colour, named "MoviePilot" for screen readers |
| `web/public/favicon.svg` | The tab icon in modern browsers |
| `web/public/favicon.ico` | 16, 32 and 48 px fallback for older browsers |
| `web/public/apple-touch-icon.png` | 180 px, the M on plum, for "Add to Home Screen" on iPhone (iOS rounds the corners) |
| `web/public/brand/` | For slides: the wordmark in yellow and in plum (for light backgrounds), and the M, as SVG and PNG |

How they were made: the letters were turned into outlines with fontTools at weight 800 and warped point by point (each point is stretched down by `1 + 0.16 × (distance from the centre / half the width)²`), so the wordmark does not depend on the font loading. The PNGs were rendered from the SVGs in a browser; the ICO holds the three PNGs.

## Tests
- Vitest: the logo is a link home, and its name is "MoviePilot".
- By hand in the browser at desktop width and 375 px: the header, and that the icon files are served with the right types.
