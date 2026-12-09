# Plan: Polish and rehearsal (roadmap feature 9)

**Status:** approved 2026-12-09.

**Goal:** the deployed site holds up during the 20-minute internal review. Done means: UI and error cases reviewed, the main-flow end-to-end test passes, the spec matches the code, and the demo is rehearsed on the deployed site.

**Out:** new features, model changes, MCP, AWS changes made without asking first. Anything the audit finds that is bigger than a fix gets raised, not built.

## 1. Audit of the UI and error cases

Checked on the local stack (signed out, desktop and mobile width, catalog stopped) and by reading the UI's error branches.

| Case | What happens now | Verdict |
|---|---|---|
| Signed out: For you, Rate, Ask | Says why to sign in, with the Google button | OK |
| Signed out: Browse, movie page | Work; the movie page says "Sign in to rate it or save it for later" | OK |
| Catalog down | Browse and the movie page say "could not be loaded" with Try again; Status shows catalog down | OK |
| Unknown movie id | "Movie not found" with a link to Browse | OK |
| Unknown page | "Page not found", with no link and no page title | **Fix:** add a link home and a title |
| Status, movie not found, page not found | Browser tab says only "MoviePilot" | **Fix:** page titles |
| Recommender down (checked live, signed in) | For you: "Your list could not be loaded" with Try again; movie page without match % and Why; Rate still offers movies; Ask: "No answer right now". Same for ~10 s after the recommender starts, while it rebuilds lists | OK |
| ai down (live) | For you and the movie page show everything but Why; Ask: "No answer right now" | OK |
| Bedrock unreachable (live, a region that does not exist) | Movie page without Why; Ask: "No answer right now" | OK |
| Fewer than 10 ratings (live, on the test stack) | For you and Ask: "3 of 10 rated, Rate 7 more" and Rate movies; movie page: "Rate 7 more to see your match" | OK |
| Rated everything suggested | "You have rated every movie we could suggest" | OK |
| Mobile (375 px) | Movie page and Ask fit; no sideways scroll | OK |
| Google button | Shows in the browser's language (Hebrew here), while the site is in English | **Fix (agreed):** force English |
| Spec, section 1 | Still says "(IMDb, RT)"; Rotten Tomatoes is gone | **Fix** (in the spec pass) |

The signed-in check found nothing to fix, so this is **one PR**. Raised, not built: on "People like you", a few little-known movies with no IMDb score rank near the top (e.g. *Retribution*, 2023, 84 %), which is a model question, not polish.

## 2. Main-flow end-to-end test (Playwright)

The flow: sign in → rate 10 movies on Rate → For you shows a list with match % → open a movie page → "Why you'll like it" → Ask returns picks.

**Agreed:** a separate test stack, run on every PR in CI.

| Part | Chosen |
|---|---|
| Stack | `compose.e2e.yaml` on top of `compose.yaml`, its own project name (`moviepilot-e2e`), port 8081 and database volume, so it never touches the dev stack on 8080. Throwaway passwords in a committed `e2e/e2e.env` (not secrets: the stack only listens on 127.0.0.1) |
| Fakes | `E2E_FAKES=1`, passed only by `compose.e2e.yaml`, switches in: a fake Google verifier in users-ratings (a credential `e2e:<name>` signs in as `<name>@example.test`), a fake explainer and a scripted fake chat in ai (parse → `get_recommendations` → answer with the first 3 found), and a fake embedder in the embed job (a fixed vector per movie built from its genres, so similar movies are close). users-ratings refuses to start with fakes and secure cookies, so production cannot run them. Langfuse stays off |
| Data | ~60 made-up movies (not TMDB data) in `e2e/movies.json`, loaded by a small catalog command; then the embed job with the fake embedder. No v2 model file, so the list uses v1 |
| Sign-in | The test posts the fake credential to `/auth/google` and reloads; Google's button itself is not clicked (it needs Google) |
| Test | Playwright, Chromium, in `e2e/` with its own `package.json`: sign in → Rate 10 movies → For you shows a list with match % → open a movie → "Why you'll like it" shows → Ask returns picks. One failure case too: ai stopped → For you still shows the list without the explanation |
| CI | A new `e2e` job, alongside the others: build, start, load, run; Playwright's report kept as an artifact when it fails. Adds a few minutes, in parallel with the other jobs |
| Local | `scripts/e2e.sh` does the same with one command, and stops the stack after |

## 3. Spec matches the code

Read the spec section by section against the code and fix what drifted. Known so far:
- Section 1: remove "RT".
- NFR5 says every LLM call is traced; the Titan embed job is not traced. Say "every Claude call".
- Test plan: the UI row names Playwright; it will exist after this PR. Say how it runs.
- Anything else the read turns up, listed in the PR.

## 4. Demo script and rehearsal checklist

A new `docs/demo.md` (tracked; no site address in it, it says "the site"):
- **Before (day of):** start the instance if stopped (it stops at 01:00, 08:00 and 16:00 Israel time; book the review between 08:00 and 16:00 and start it at least 10 minutes before); open Status, all four up; sign in on the demo account; check Langfuse and the last GitHub Actions deploy are green; have the repo, a merged PR, a CI run and the spec open in tabs.
- **20-minute script:** (1) problem and architecture, 2 min, from the spec diagrams; (2) staff use the site: sign in, onboarding, For you with the method toggle, a movie page with "Why you'll like it", Ask; (3) one failure on purpose: Status page and what each outage does (NFR2), shown on the local stack or by a test, not by breaking production; (4) Langfuse: one `why-youll-like-it` and one `what-should-i-watch` trace with tool steps, tokens and cost; (5) repo: a PR with review and green CI, the deploy run on merge, the tests with externals mocked, the OpenAPI contracts.
- **If the instance is stopped mid-review:** how to start it (README command) and that it is back within a minute; the local stack as fallback.
- **Rehearsal:** we run the script once on the deployed site together, time it, and fix what breaks.

## Order of work
1. Small UI fixes (page titles, 404 link, button language) with tests.
2. Fakes behind `E2E_FAKES`, with unit tests, including the refusal with secure cookies.
3. Fixture, `compose.e2e.yaml`, Playwright test, `scripts/e2e.sh`; run it locally, including the ai-stopped case.
4. CI job.
5. Spec pass; `docs/demo.md`; roadmap status.
6. Signed-in audit with you on the local stack; fix what it finds (or a second PR if it is a lot).
7. PR. After merge (or before, as you prefer): rehearsal on the deployed site together.

## After review (fresh chat)
- `scripts/e2e.sh` cleaned up from inside `e2e/` with relative paths, so it exited 1 after the tests passed (CI red, deploys would be blocked); now absolute paths. Checked by a full run without `KEEP`: exit 0, nothing left running.
- The CI job has a 30-minute limit and keeps the stack's logs (`e2e/compose.log`) with Playwright's report when it fails.
- ai refuses `E2E_FAKES` when `LANGFUSE_ENVIRONMENT` is `production`, like users-ratings does with secure cookies.
