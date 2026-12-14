# Demo: the 20-minute internal review

Staff use the deployed site themselves, then look at the repo. This is the order, the timing and what to have open. "The site" is the deployed address (kept in SSM `/moviepilot/SITE_ADDRESS`, not in the repo).

## The day before
- [ ] Book the review between 08:00 and 16:00 Israel time: the course account stops the instance at 01:00, 08:00 and 16:00.
- [ ] `main` is deployed: the last **Deploy** run in GitHub Actions is green, and the site's Status page shows that commit.
- [ ] The demo account has 10+ ratings, a few on the watchlist, and a couple of earlier Ask answers in Langfuse.
- [ ] Langfuse: one recent `why-youll-like-it` and one `what-should-i-watch` trace in the `production` environment, opened once to check they load.
- [ ] The local stack starts (`docker compose up -d`), as a fallback and to show an outage.

## 15 minutes before
- [ ] Start the instance if it is stopped: `aws ec2 start-instances --instance-ids <InstanceId>` (README, "Day to day"). The site is back within a minute.
- [ ] Status page: all four services up.
- [ ] Signed in on the demo account in one browser window; a private window ready for a staff member to sign in with their own Google account.
- [ ] Tabs open: the site, the spec (`docs/spec.md` on GitHub), the merged PR list, one PR with its review and checks (#17, the agent), the Actions tab (a CI run on a PR and a Deploy run on `main`), Langfuse.

## The 20 minutes

| Min | What | Show |
|---|---|---|
| 0–2 | The problem and the slice | Spec sections 1–2 and the architecture diagram (section 4): four services over HTTP, one schema each, one origin through CloudFront (section 7: the UI from S3, `/api` to EC2, ACM certificate) |
| 2–4 | Sign in and onboarding | A staff member signs in with Google in the private window and rates on **Rate**: the next movie adapts to their answers; "Haven't seen" and "Add to watchlist" |
| 4–7 | For you | On the demo account: the list with match %, the method toggle (People like you / Predicted / Similar), the top pick's **Why you'll like it** naming their own ratings |
| 7–9 | Movie page | Search a movie, open it: TMDB, IMDb and Metacritic scores, match %, Why you'll like it; rate it and see the list update |
| 9–12 | Ask AI | "Something like Arrival but lighter, under 2 hours": Looking for, 3–5 picks with reasons; then Langfuse: the `what-should-i-watch` trace, its parse step, each Claude call with tokens and cost, each tool call with input and output |
| 12–14 | Not the happy path | Errors are RFC 7807 with a stable `type` (open `/api/users-ratings/me` in a private window: `401`, `application/problem+json`, `not_signed_in`); NFR2 table in the spec; on the **local** stack, `docker compose stop ai`: For you still shows, without explanations, and Ask says it has no answer. Never break the deployed site for this |
| 14–17 | Repo, CI and CD | The PR list (one feature per branch), a PR's checks: Python tests with externals mocked, UI tests, the end-to-end test, infra lint; the Deploy run on merge: checks → ARM images → ECR → SSM deploy to EC2; the OpenAPI contracts in `contracts/openapi/` |
| 17–20 | Questions | Spec sections 7 (cloud) and 9 (decisions) for the "why" questions |

## If something goes wrong
- **The site loads but shows "could not load" everywhere:** the instance was probably stopped (the UI comes from S3, so it still loads). Start it (above), carry on with the repo part meanwhile, and come back in a minute.
- **Ask or Why is slow or fails:** Bedrock trouble. Say what the user sees (NFR2), show the trace's error level in Langfuse, and move on.
- **Google sign-in fails for a staff member:** use the demo account.
- **Nothing on AWS works:** run the same flow on the local stack (`http://localhost:8080`).

## Rehearsal checklist
- [ ] Run the 20 minutes once on the deployed site with a timer, start to finish, out loud.
- [ ] Every step above worked; note anything slow or confusing and fix it (or decide to skip it).
- [ ] The answers to: why four services; why Postgres on EC2 and not RDS; how a deploy reaches EC2 without AWS keys in GitHub (OIDC); what replaced Caddy and why CloudFront rather than a load balancer; how internal paths stay blocked (the CloudFront Function, the security group, the secret header); what happens when the instance stops; how v2 was shown to beat v1; what Langfuse shows; what the end-to-end test fakes and why.
