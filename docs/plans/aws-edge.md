# Plan: AWS services instead of Caddy (asked by the course staff)

**Goal:** in production, AWS services do what Caddy does today: HTTPS, serving the UI, routing `/api/<service>/*`, blocking internal paths. The site keeps its subdomain, sign-in, cookies and every feature. The site keeps working until the switch, and the switch can be undone.

**Out:** new features, a second environment, changes to the services' APIs, working around the course's auto-stop.

## What Caddy does today
| # | Job | Locally (`compose.yaml`, `:8080`) | Production (EC2) |
|---|---|---|---|
| 1 | Serves the React build (`/srv`); any unknown path gets `index.html` (client routing); a missing `/assets/*` file is a real 404 | yes | yes |
| 2 | Routes `/api/<service>/*` to the 4 services and **strips the prefix** (`handle_path`). The services need it stripped: uvicorn's `--root-path /api/<service>` prepends the prefix again | yes | yes |
| 3 | 404 for `/api/recommender/profiles/*` (internal recompute, also guarded by `INTERNAL_SECRET`) and for any other `/api/*` | yes | yes |
| 4 | Its own errors as RFC 7807 `problem+json`: 502/503/504 when a service is down, 404, 405 | yes | yes |
| 5 | HTTPS: Let's Encrypt certificate for `SITE_ADDRESS` (SSM), renewed automatically, stored on the data volume (`/mnt/data/caddy`); http → https redirect; HTTP/3 | no (plain http) | yes |
| 6 | One origin for the browser: the session cookie (HttpOnly, `Secure`, `SameSite=Lax`, `Path=/`, no `Domain`) reaches every service; no CORS | yes | yes |
| 7 | Adds `X-Forwarded-For/Proto`; the services trust them (`FORWARDED_ALLOW_IPS=*`) because only Caddy reaches them | yes | yes |
| 8 | The only open ports (80, 443); the services publish none | — | yes |
| 9 | The OMDB Lambda reaches catalog through it (`https://<site>/api/catalog`); a 502/503/504 means "EC2 stopped" | — | yes |
| 10 | `npm run dev` proxies `/api` to it; the e2e stack (`:8081`) uses it | yes | — |

Not done by Caddy: compression, cache headers (only ETag/Last-Modified), security headers.

## What the course account allows (read-only checks, 2026-12-14)
- `students` group: `AdministratorAccess` with denies on EC2 sizes, EBS types/size, reserved purchases and Bedrock models. Nothing on CloudFront, ACM, ELB, API Gateway, S3 or Route 53. Simulated as allowed: CloudFront distributions, functions, origin access control, VPC origins; ACM certificates; ALB, target groups, listeners; API Gateway; WAF.
- Other students already run 4 CloudFront distributions, an ALB and 2 ACM certificates here, so the organization's service control policies allow them too.
- The default VPC has **one subnet** (`us-east-1a`). An ALB needs two Availability Zones, so it would need a new subnet in the shared default VPC.
- CloudFront's origin-facing prefix list exists (`com.amazonaws.global.cloudfront.origin-facing`); it counts as ~55 rules in a security group (limit 60).
- CloudFront VPC origins (a private origin) are meant for instances in **private** subnets; ours is in a public subnet (it needs the public IP to reach ECR, SSM, S3 and Bedrock, with no NAT). Not used.
- **DNS:** the domain is on Netlify DNS (NS1). Our subdomain is an A record to the Elastic IP, TTL 3600. No CAA record, so Amazon may issue certificates. ACM validation = one CNAME that you add on Netlify; the switch = you replace the A record with a CNAME.
- Google sign-in uses Google Identity Services with a JavaScript origin, no redirect URI. As long as the site keeps its address, the Google client needs no change.

## Options

### A. CloudFront + S3 for the UI, EC2 for the API (recommended)
| Caddy job | Replaced by |
|---|---|
| 1 UI | A new private bucket `moviepilot-web-<account>`, read only by CloudFront (origin access control). A CloudFront Function sends paths without a file extension to `/index.html`; `/assets/*` cached for a year, `index.html` never |
| 2 Routing | One cache behavior per service (`/api/users-ratings/*`, …), each to its own port on EC2 (8001–8004, published by `compose.prod.yaml`). A viewer-request CloudFront Function strips `/api/<service>`. No caching, every cookie, header and query string forwarded |
| 3 Blocking | Behaviors `/api/recommender/profiles/*` and `/api/*` → a CloudFront Function that answers `404 problem+json` at the edge; the request never reaches EC2 |
| 4 Errors | Services' own errors pass through unchanged. CloudFront's own 502/504 (service or EC2 down) come as CloudFront's HTML, not `problem+json`: the UI reads only the status, and the Lambda too. (A custom error page would also replace the services' own 503/504 bodies, e.g. `agent_unavailable`, so we don't add one) |
| 5 HTTPS | ACM certificate (free, auto-renewed) on the distribution; http → https by CloudFront; HTTP/2 and HTTP/3. Caddy's certificate folder goes |
| 6 One origin | Unchanged: the browser still sees one origin, so cookies, `SameSite=Lax` and `Secure` stay as they are |
| 7 Forwarded | CloudFront sends `X-Forwarded-For`, and `CloudFront-Forwarded-Proto` when asked (origin request policy); nothing in the services depends on the scheme |
| 8 Exposure | A new security group `moviepilot-origin`: ports 8001–8004 only from CloudFront's prefix list. 80/443 closed after the switch. Since any CloudFront distribution could reach those ports, CloudFront adds a secret header (`X-Origin-Verify`, from SSM) and a small check in `libs/common` refuses a request that came through CloudFront (it carries `X-Amz-Cf-Id`, which CloudFront always adds) without that header (`403 problem+json`). Calls between services and Docker's health checks don't come through CloudFront, so they are unchanged |
| 9 Lambda | Same URL, now through CloudFront; EC2 stopped gives 502/504 as before |

- **Cost:** about **$0** more. CloudFront's always-free tier (1 TB, 10 M requests, 2 M function runs a month), ACM free, S3 cents. The Elastic IP stays (the origin's address, and EC2's way out).
- **Bonus:** with EC2 stopped, the UI still loads from S3 and shows its "could not load" states instead of no site at all.
- **Effort:** ~1 day. Template (bucket, certificate, distribution, 2 functions, security group), `compose.prod.yaml` ports, the header check, `release.sh` uploads the UI build to S3 and invalidates `index.html`, deploy role gets `s3:PutObject` on the web bucket and `cloudfront:CreateInvalidation`.
- **CI/CD:** the UI is built in the deploy job and synced to S3 (no `web` image in production). A test runs the CloudFront Functions' JavaScript (routing and blocking, now tested in CI, which Caddy never was). cfn-lint as now.
- **Cookies / Google:** no change (same address, one origin).
- **Risk before the review:** low to medium. A certificate needs one DNS record; CloudFront takes ~5–10 min per change. The switch is one DNS record, and Caddy keeps running on 80/443 until we are sure, so rollback is putting the A record back.

### B. Application Load Balancer + ACM
| Caddy job | Replaced by |
|---|---|
| 1 UI | An ALB cannot serve files: a static-file container stays on EC2 (nginx or similar), i.e. Caddy's job moves to another web server |
| 2 Routing | Listener rules by path → 4 target groups (ports 8001–8004). An ALB **cannot strip prefixes**: each service must serve under `/api/<service>` (drop `--root-path`, mount the app under the prefix; touches every service and its tests) |
| 3 Blocking | Listener rules with fixed `404 problem+json` responses |
| 4 Errors | ALB's own 502/503 are HTML |
| 5 HTTPS | ACM on the 443 listener; 80 → 443 redirect rule |
| 8 Exposure | Instance security group open only to the ALB's security group (no secret header needed) |

- **Cost:** about **+$25 a month**, billed every hour even while EC2 is stopped (ALB ~$16.50, 2 public IPv4 ~$7.30, LCUs ~$1). Roughly 2.5× today's bill.
- **Effort:** ~1.5 days; a new subnet in `us-east-1b` in the shared default VPC; every service changes how it is mounted.
- **Cookies / Google:** no change. **CI/CD:** mostly unchanged (the `web` image becomes nginx).
- **Risk:** medium: the service mounting change touches every API path, and the ALB costs from the hour it exists.

### C. CloudFront + S3 for the UI, API Gateway (HTTP API) for the API
As A for the UI and HTTPS; `/api/*` goes from CloudFront to an HTTP API whose routes `/api/<service>/{proxy+}` call `http://<EC2>:800x/{proxy}` (prefix stripped by the route), `/api/recommender/profiles/{proxy+}` has no integration (404).
- **Pros:** API Gateway's own throttling and access logs per route.
- **Cons:** a second hop and second service for the same routing CloudFront already does; 30 s limit (fine: Ask uses 20 s); API Gateway's 404/502 are its own JSON (`{"message":...}`), not `problem+json`; the EC2 ports are open to API Gateway's whole regional range (no prefix list), so the secret header is a must.
- **Cost:** ~$0 (HTTP API $1 per million requests). **Effort:** ~1.5 days. **Risk:** medium (more moving parts to debug before the review).

## Recommendation
**A.** It replaces every Caddy job with managed AWS services (CloudFront, ACM, S3, CloudFront Functions), costs nothing extra, keeps the services and the cookie setup as they are, makes the routing rules testable in CI, and keeps the UI up while EC2 is stopped. B costs ~$25 a month and still needs a web server on EC2; C adds a service without a job of its own.

## Switch and rollback (option A)
1. Stack update 1: bucket, certificate (waits for validation), security group, functions, distribution with the alternate domain name. Services also published on 8001–8004; **Caddy keeps 80/443**, the site is unchanged.
2. You add the ACM validation CNAME on Netlify; a day before the switch you lower the A record's TTL to 60 s.
3. Check through CloudFront before any DNS change: `curl --resolve <site>:443:<CloudFront IP>` (HTTPS, UI, API, blocked paths, missing header → 403).
4. **Switch:** you replace the A record with a CNAME to the distribution. Verify on the site (HTTPS, sign-in, rating, For you, Why you'll like it, Ask, internal paths blocked, a failure case).
5. **Rollback** (until step 6): put the A record back; Caddy is still serving with its certificate.
6. After a stable day (or after the review, your call): stack update 2 closes 80/443; a release drops Caddy from production.

## Decided
- Option A, approved 2026-12-14. Local development keeps Caddy (`compose.yaml`, `npm run dev`, the e2e stack): the suggested default, as the questions about local development, the staff's wishes and the review date got no answer.
- In production Caddy stays on 80/443 as the way back until you decide to remove it. **That way back ends on 2027-03-07**, when Caddy's certificate expires: since the switch, its renewal checks reach CloudFront, so it cannot renew. Remove Caddy from production (step 6) before then.

## Changed while building
- The CloudFront rule is added to the existing `moviepilot-web` group, not a new group on the instance: the stack's preview showed that changing the instance's groups might replace the instance.
- The A record's TTL could not be lowered: Netlify only lets a record be deleted and added again, which would take the name off DNS for a moment. Skipped: during the switch both Caddy and CloudFront serve the same site, so the hour of mixed answers does no harm; a rollback would also take up to an hour.
- The certificate came in its own stack update (`Edge=certificate`), the distribution in the next (`Edge=on`), each previewed as a change set first: only additions.
- The first release with these changes ran from this branch on a Mac (`infra/aws/release.sh`), as in the deployment feature, so everything could be checked through CloudFront before the PR.

## Checked on AWS (2026-12-14)
- Before the switch, through CloudFront with the real name (`curl --resolve`): Amazon certificate for the subdomain; http → https; UI pages 200 from S3, a missing built file 404; the four health checks and a search 200; `/me` signed out 401 `problem+json`; the recompute path (also `%70rofiles`) and unknown `/api` paths 404 `problem+json` from the edge; a service port straight from the internet times out.
- On the instance: a request with CloudFront's header but not our secret → 403 `forbidden_origin`; without CloudFront's header and between services on the Docker network → 200.
- After the switch, in a browser on the site: served by CloudFront; Google sign-in; rating (4 movies on Rate); For you with Why you'll like it; Ask (3 picks with reasons in ~10 s); only Google's `g_state` cookie is visible to scripts (the session cookie stays HttpOnly). Failure cases: Ask with 2 characters 422, a missing movie 404 `movie_not_found`, the OMDB reservation with a wrong secret 401 (the Lambda's route reaches catalog).
- Not checked here: a service down behind CloudFront (stopping one on the live site was refused; the e2e test covers ai down locally), and the Lambda's next scheduled run.
- Found: the live schedule `moviepilot-omdb-hourly` is `rate(6 hour)`, while the template says `rate(1 hour)`: changed outside the stack. Left as it is.

## After review
- `/api/<service>` with no slash after it fell to the `/api/*` behavior, whose origin is the UI bucket, and the function rewrote it to `/`: CloudFront answered with the bucket's file list (only the public UI build). The function now answers 404 for it, and the distribution may no longer list the bucket at all (a missing file is S3's 403 instead of 404).
- The CloudFront Function tests fail instead of skipping when Node is missing in CI; `release.sh` removes the UI build folder on any exit.
- Known limits, left as they are: the services see the EC2 host name, not the site's (CloudFront keeps `Host` for the origin), so a trailing-slash redirect would point at the instance's address; the UI never makes one. The origin check relies on CloudFront always adding `X-Amz-Cf-Id`, which it does and which another distribution cannot remove. `Edge=off` is not a way back: the stack cannot delete the web bucket while it holds files.
