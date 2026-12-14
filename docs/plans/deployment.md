# Plan: Deployment (roadmap feature 5)

**Goal:** a merge to `main` reaches the site on its subdomain over HTTPS; the OMDB job runs as a scheduled Lambda; stop/start and restoring an S3 backup are tested; the local database is copied to EC2.

**Out:** the AI features, Recommender v2, new product features, a staging environment, auto-starting EC2.

## What the course account allows (checked read-only, 2026-12-07)
- The `students` group has `AdministratorAccess` plus three denies: EC2 only `t2/t3/t4g` nano–medium (and `t2/t3.xlarge`), EBS only `gp2/gp3/standard` and at most 50 GB per volume, no reserved purchases, and Bedrock invoke only for Claude and Nova.
- Simulated as allowed: create IAM roles and pass them, ECR, Lambda, EventBridge Scheduler, SSM parameters, S3 buckets, run instances, Elastic IPs, EBS volumes. The account is in an AWS Organization; its service control policies cannot be read from here, so a hidden deny would show up only on the first create.
- The account is **shared with the other students** (their instances, buckets and roles are there). Every resource is named `moviepilot-…` and tagged `Project=moviepilot`; no policy grants anything outside those names.
- A GitHub OIDC provider already exists in the account: reused, not changed.
- The course's auto-stop (`learning-budget-keeper`) stops instances at 01:00, 08:00 and 16:00 Israel time. We do not work around it.

## Choices

| Choice | Chosen | Alternatives |
|---|---|---|
| Region | `us-east-1` (Bedrock, the account's default) | — |
| Instance | `t4g.small` (ARM, 2 vCPU, 2 GB) plus a 2 GB swap file. Resize to `t4g.medium` with a stop, when features 6–7 need it | `t4g.medium` (4 GB, twice the price); `t3.small` (x86, same RAM, ~25 % dearer) |
| Disks | Root 16 GB gp3 (OS, Docker images). Data 10 GB gp3, its own volume, kept when the instance is deleted: Postgres and Caddy's certificates | One disk (lost with the instance) |
| Infrastructure as code | One CloudFormation template, `infra/aws/moviepilot.yaml`, checked by `cfn-lint` in CI | Shell scripts of CLI calls (hard to review and to delete); CDK/Terraform (another toolchain) |
| Images | Built for ARM on GitHub's free ARM runners (public repo), pushed to ECR as `moviepilot/<name>:<git sha>` and `:latest` | Building on EC2 (slow, uses the small instance's memory) |
| GitHub → AWS | **OIDC role**, trusted only for pushes to `main` of `misterem/MoviePilot`. No AWS keys in GitHub | Access keys in GitHub secrets (long-lived, leak risk) |
| Merge → EC2 | After the tests pass: push images, upload the release files (prod compose file, scripts) to S3, then, **if the instance is running**, an SSM Run Command runs `deploy.sh` (backup, pull, `up -d`, wait for health). If it is stopped, the job says so and passes; the next boot pulls `latest` | Starting the instance from CI (works around auto-stop); SSH (an open port and a key in GitHub) |
| Shell access | SSM Session Manager; no SSH port, no key pair | SSH |
| Bedrock on EC2 | Nothing on EC2 calls Bedrock in this feature: the vectors come with the copied database. The Bedrock API key goes to SSM (`/moviepilot/AWS_BEARER_TOKEN_BEDROCK`) so the embed job can run on EC2 and feature 6 can use it. The instance role gets **no** Bedrock permission now | An instance role allowed to call Titan (the course's deny is on the `students` group, not on roles, but that would get around the course's limit) |
| Secrets | SSM Parameter Store under `/moviepilot/`, SecureString. At boot a script writes them to a root-only `.env` on a RAM disk. The domain is one of them, so it stays out of the repo | Secrets Manager (costs per secret); CloudFormation parameters (visible in the console) |
| Database passwords | Random hex (no `%` or `@`, so they are safe in `DATABASE_URL`) | URL-escaping in compose (compose cannot) |
| OMDB job | Lambda `moviepilot-omdb-enricher` (ARM container image of the existing job), every hour by EventBridge Scheduler, one run at a time. It calls catalog through Caddy over HTTPS with `ENRICHER_SECRET`. It stops reserving movies 7.5 min before its 15-min limit (the slowest batch takes 400 s); the next hour continues. Catalog unreachable (EC2 stopped): logs it and ends without an error, so a stopped site is not an alarm every hour | Cron on EC2 (misses everything while stopped, which is most of the time) |
| Backups | `pg_dump -Fc` to `s3://moviepilot-…/backups/`, at boot, before each deploy and every 2 h (systemd timer). Kept 14 days | EBS snapshots (no off-instance restore test) |

## Protecting internal endpoints in production
- Security group: only 80 and 443 in. Postgres and the services publish no ports; only Caddy does.
- Caddy answers 404 for `/api/recommender/profiles/*` (the recompute call, users-ratings → recommender only), on top of its `INTERNAL_SECRET` check.
- The OMDB endpoints stay reachable, because the Lambda is outside; they need `ENRICHER_SECRET`.
- IMDSv2 required with a hop limit of 1, so containers cannot borrow the instance role. Feature 6 may raise it to 2 when the ai service calls Claude.
- Uvicorn trusts `X-Forwarded-*` (`FORWARDED_ALLOW_IPS=*`): safe because only Caddy can reach the services. The session cookie stays `Secure`.

## Stop and start
**Boot order** (`moviepilot.service`, after Docker and the network):
1. The data volume is mounted (`/etc/fstab` by label).
2. `/moviepilot/*` from SSM → `.env`; the release files from S3.
3. Log in to ECR, `docker compose pull`. If that fails, it starts the images already on disk.
4. If the Postgres folder is empty (new volume): start Postgres alone, restore the newest backup from S3 if there is one.
5. `docker compose up -d`, then a backup.

**While stopped:** nothing runs on EC2. The Lambda still fires hourly, finds catalog unreachable and ends; when the site is back, the next run catches up (still at most 980 calls a UTC day, counted in catalog). A merge while stopped is picked up at the next boot.

**Restoring:** `restore.sh [backup]` restores the newest (or a named) backup. Test: restore into a scratch database and compare row counts; plus the real path, a new empty volume restored at boot (that is how the local database gets there).

## Copying the local database
`infra/aws/push-local-db.sh` (run by you, locally): `pg_dump` of the local compose database → `backups/` in S3. The first boot finds an empty data volume and restores it. Roles and schemas come from `init.sh` with the production passwords; the dump brings tables and data (alembic versions included).
After the copy, the **local OMDB job must stop**: both would spend the same OMDB key's 1,000 calls a day, counted separately.

## Resources (all created by the CloudFormation stack `moviepilot`, after your approval)
1. S3 bucket `moviepilot-<account id>`: `backups/` (expire after 14 days) and `release/`; private, encrypted, kept if the stack is deleted.
2. 6 ECR repositories `moviepilot/{users-ratings,catalog,recommender,ai,web,omdb-enricher}`, keeping the last 5 images.
3. Security group `moviepilot-web`: 80 and 443 in.
4. EC2 `moviepilot`, `t4g.small`, Amazon Linux 2023 ARM, 16 GB gp3 root, IMDSv2.
5. EBS volume `moviepilot-data`, 10 GB gp3, attached as the data disk; kept (snapshot) if the stack is deleted.
6. Elastic IP `moviepilot`, attached to the instance.
7. IAM roles: `moviepilot-ec2` (SSM agent, pull from the 6 repos, read/write the bucket, read `/moviepilot/*`, write its log group); `moviepilot-github-deploy` (OIDC, `main` only: push to the repos, write `release/`, run the deploy command on this instance, update the Lambda); `moviepilot-omdb-lambda` (logs, read 3 parameters); `moviepilot-scheduler` (invoke that Lambda).
8. Lambda `moviepilot-omdb-enricher` (ARM, 256 MB, 15 min, concurrency 1). Created in a second pass, once its image is in ECR.
9. EventBridge schedule `moviepilot-omdb-hourly`.
10. CloudWatch log groups for the containers and the Lambda, 14 days.

Not in the stack: the SSM parameters (you create them with `infra/aws/put-secrets.sh`, which generates the random ones and asks for the API keys without echoing), the DNS record (you, on Netlify) and one GitHub variable (`AWS_DEPLOY_ROLE_ARN`).

## Cost (us-east-1, per month)
| Item | 24/7 | Realistic (auto-stop, ~8 h a day) |
|---|---|---|
| t4g.small | $12.30 | ~$4 |
| EBS 26 GB gp3 (billed while stopped) | $2.10 | $2.10 |
| Elastic IP (public IPv4, billed always) | $3.65 | $3.65 |
| ECR, S3, logs, Lambda, Scheduler, SSM | < $1.50 | < $1 |
| **Total** | **≈ $19** | **≈ $10** |
`t4g.medium` adds about $12 (24/7).

## What you do (I give exact commands when we get there)
1. Run `infra/aws/put-secrets.sh` (SSM). Keep the Google client; add `https://<subdomain>` to its JavaScript origins.
2. On Netlify: an A record for the subdomain → the Elastic IP (I give you the IP after the stack is created).
3. GitHub → Settings → Variables: `AWS_DEPLOY_ROLE_ARN` (a stack output).
4. Run `infra/aws/push-local-db.sh` once, then stop running the OMDB job locally.

## Steps
1. Prod-ready images and config: `image:` names, Caddy site address from env with certificates on the data disk, the recompute block, `FORWARDED_ALLOW_IPS`, TCP keepalives on DB connections (the "frozen Postgres" leftover).
2. Lambda handler around `enricher.run` with a deadline and the "catalog unreachable" end; tests first (fake catalog, moto for SSM).
3. EC2 scripts (`boot.sh`, `deploy.sh`, `backup.sh`, `restore.sh`, `render-env.sh`) and systemd units; a CI test runs backup → restore against a real Postgres with moto as S3, plus `shellcheck`.
4. CloudFormation template + `cfn-lint` in CI; `put-secrets.sh`, `push-local-db.sh`.
5. Deploy workflow (`.github/workflows/deploy.yml`): tests → ARM images → ECR → release files → SSM deploy or "stopped, next boot".
6. Create the stack (first pass), you set SSM/DNS/GitHub, copy the database, first boot, then the Lambda (second pass).
7. Checks: HTTPS on the subdomain, sign-in, a merge reaching the site, stop/start coming back with no manual step, a restore test, the Lambda run with EC2 running and stopped, a deploy while stopped.
8. Spec (cloud section, CI/CD, the Bedrock route), README (deploy and operate), roadmap status; PR; walk-through.

## Changed while building
- The systemd units are written by the instance's user data (in the template), not shipped in the release: the first boot needs them before any release exists. Changing them later means editing the template for new instances, and the file on the running instance.
- Release files are downloaded with `aws s3 sync --exact-timestamps`: without it a download skips a changed file of the same size. A stop/start test found it (the boot kept the old `VERSION`).
- Boot decides "restore or not" by asking the database (no movies), not by looking at the folder: Docker restarts containers before the boot script runs.
- No statement timeout: TCP keepalives cover a database host that went away; a frozen (paused) Postgres process is not covered, and on EC2 everything stops together.
- Bootstrapping: the first release was run from a Mac with the same `release.sh` the workflow runs, because the OIDC role trusts only `main`. The workflow itself runs for the first time when this PR is merged.

## Checked on AWS (2026-12-07)
- First boot on an empty volume restored the local copy (5,000 movies, 5,000 vectors, ratings, users) from S3; HTTPS with a valid certificate; all four health checks; recompute is 404 from outside; http redirects to https.
- `restore.sh --check`: every table's row count matched the live database.
- Stopped: the Lambda ended with `catalog_unreachable`, no error; a release uploaded everything and said the instance would take it at its next boot. Started: the site answered within 30 s, with no manual step.
- Running: a release backed up, pulled and moved every service to the new images.
- The Lambda with the site up reached catalog and stopped at today's limit (already used by the local job).

## After review
- An S3 error when listing backups fails the boot (systemd tries again every 5 minutes, at most 10 times) instead of counting as "no backup", which would have started an empty site whose dumps became the newest backups. Also, a database without movies is never backed up.
- A restore always starts the services again, even when it fails.
- `put-secrets.sh --replace` refuses database passwords; the README explains how to change one.
- The instance may write only `backups/` in S3, not the release files it runs.
- The Lambda stops reserving 7.5 minutes before its limit (the slowest batch takes 400 s).
- A backup when the instance stops.
- Docs: what "kept" means for the data volume and how to replace the instance, the shared account as a known limit, rollback by reverting on `main`. The deploy job's actions are pinned to commits.
- Added at the user's request: the Status page shows the commit of the live release (passed into the UI build by `release.sh`), linked to it on GitHub.
- From the re-check: a database without movies is skipped by `backup.sh` without an error, so a deploy to a new, empty site goes ahead. Deploys also run the boot's "restore if empty" step, so a new stack whose first boot gave up before the first release still gets its database.

## After the merge
- The first deploy run could not sign in to AWS: this repository uses GitHub's immutable OIDC subjects (`repo:misterem@<owner id>/MoviePilot@<repo id>:ref:refs/heads/main`), and the role trusted the old form. The trust now names the immutable subject, which a renamed or re-created repository cannot match. Re-run, the deploy put the merge commit on the site (Status page). Roadmap: Done.
- `aws cloudformation deploy` keeps a stack's earlier parameter values: a changed default in the template needs `--parameter-overrides`.

## Later: AWS services instead of Caddy
At the course staff's request, CloudFront (ACM certificate, the UI in S3, CloudFront Functions for routing) replaced Caddy in production; see [aws-edge.md](aws-edge.md). The sections above describe Caddy as it was.
