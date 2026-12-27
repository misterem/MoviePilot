# MoviePilot

Rate movies you've seen, get a personal match % on every movie, and ask for what to watch next.

- [Spec](docs/spec.md): the design
- [Roadmap](docs/roadmap.md): feature order and status
- [Contributing](CONTRIBUTING.md): how changes are made

## Run it
Needs Docker.

```bash
cp .env.example .env   # first time only, then set JWT_SECRET (see below)
docker compose up --build
```

Open http://localhost:8080. The **Status** page shows the four services. API docs: `http://localhost:8080/api/<service>/docs`, where `<service>` is `users-ratings`, `catalog`, `recommender` or `ai`.

`docker compose down` stops it and keeps the data; `docker compose down -v` also deletes the database.

## Sign in with Google
1. In the [Google Cloud console](https://console.developers.google.com/auth/clients), create a client of type **Web application**. Authorized JavaScript origins: `http://localhost`, `http://localhost:8080` and `http://localhost:5173` (for `npm run dev`). No redirect URI or client secret is needed.
2. Put its client ID in `.env` as `GOOGLE_CLIENT_ID`, and set `JWT_SECRET` and `INTERNAL_SECRET` to your own random values (`openssl rand -hex 32`).

Without a client ID the site still runs; sign-in is shown as unavailable.

## Fill the catalog
1. Put `TMDB_API_KEY` (the v3 key), `OMDB_API_KEY` and `ENRICHER_SECRET` in `.env`.
2. Download [MovieLens 32M](https://files.grouplens.org/datasets/movielens/ml-32m.zip) (239 MB, non-commercial use) to `data/ml-32m.zip`.
3. With the stack running:

```bash
docker compose run --rm seed            # movies from TMDB; run again to continue or refresh (also fills in languages)
docker compose run --rm omdb-enricher   # scores from OMDB, up to 980 a day; run again each day
```

## Turn on recommendations
The match % and "For you" need one embedding per movie, made once through Amazon Bedrock (Titan Text Embeddings V2, about $0.02 for 5,000 movies). Only this job and "Why you'll like it" use AWS.

1. Get access to **Titan Text Embeddings V2** (`amazon.titan-embed-text-v2:0`) in one of two ways:
   - a **Bedrock API key** that may call it: put it in `.env` as `AWS_BEARER_TOKEN_BEDROCK`;
   - or a **profile** in `~/.aws` that may call `bedrock:InvokeModel` on `arn:aws:bedrock:<region>::foundation-model/amazon.titan-embed-text-v2:0`: put its name in `.env` as `AWS_PROFILE`.
2. Put the region in `.env` as `AWS_REGION`.
3. With the stack running and the catalog filled:

```bash
docker compose run --rm embed   # run again after a new seed, or to continue after a stop
```

It skips movies whose text has not changed, so a run that stops (Bedrock throttled, credentials expired, Ctrl+C) continues where it stopped. Only this job and the ai service get the key, and `~/.aws` read-only.

## Turn on "Why you'll like it"
The top pick on For you and every movie page say why you may like the movie: two sentences from Claude Haiku 4.5 on Amazon Bedrock (`us.anthropic.claude-haiku-4-5-20251001-v1:0`, about $0.001 each), based on your ratings of the movies most like it. They are cached, and made again only when what they are based on changes; at most 80 new ones a day for all users together (`EXPLANATIONS_PER_DAY`).

1. The same Bedrock access as the embed job (`AWS_BEARER_TOKEN_BEDROCK` or `AWS_PROFILE`, and `AWS_REGION` in `.env`), allowed to call that Claude model. Another model: set `EXPLAIN_MODEL`.
2. Optional, to see every Claude call (prompt, answer, tokens, cost, time): a free [Langfuse Cloud](https://cloud.langfuse.com) project. Its API keys go in `.env` as `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY`, and its region's address as `LANGFUSE_HOST`. Without them nothing is traced.

Without Bedrock the site works as before; the explanation is left out.

## Ask what to watch
The **Ask** page takes a request in your own words ("something like Arrival but lighter, under 2 h") and answers with 3 to 5 movies you have not rated, each with your match % and a reason. An agent in the ai service (LangGraph, Claude Haiku 4.5 on Bedrock, about $0.02 and 6–8 s a request) turns the request into filters, asks catalog for the movies that pass and the recommender to rank them for you, and grounds each reason in your ratings. It needs the same Bedrock access as "Why you'll like it", sign-in and 10 ratings; at most 5 requests per user an hour and 12 a day for all users together (`ASKS_PER_HOUR` and `ASKS_PER_DAY` in `.env`). With Langfuse keys set, each request is one trace with every Claude call and tool call in it.

## Train recommender v2
"People like you" on For you is a matrix factorization model trained on MovieLens 32M (`data/ml-32m.zip`, see above). After the embed job:

```bash
docker compose run --rm train   # about 40 minutes; needs about 3 GB of memory for Docker
```

It trains on 80 % of the MovieLens users, compares v2 with v1 on 10 % it never saw, prints the results, and saves `data/models/collaborative.npz` only if v2 beats v1. Restart the recommender to load it (`docker compose restart recommender`); it then rebuilds every user's lists. Without the file, the site works as before and the button is hidden. To try other settings without saving: `docker compose run --rm train python -m recommender.train /data/ml-32m.zip --split validation --factors 32`. To compare rate feeds by simulating onboarding (about 25 minutes; `--no-v1` skips the slow v1 feed, 2 minutes): `docker compose run --rm train python -m recommender.feed_compare /data/ml-32m.zip --split test --users 1000`.

On the deployed site: `infra/aws/put-model.sh` uploads the file to S3, and the next deploy or boot copies it to the instance (`--remove` takes it away again).

## Deploy to AWS
CloudFront serves the site: the UI from S3, `/api` from one EC2 instance (see [spec section 7](docs/spec.md#7-cloud-architecture)). Everything is in the CloudFormation stack `moviepilot` (`infra/aws/moviepilot.yaml`, region `us-east-1`). A merge to `main` deploys to the live site by itself (`.github/workflows/deploy.yml`).

**Which account:** the live site has its own AWS account; the course account can serve as a lab for trying a feature on AWS. Every script run by hand needs `AWS_PROFILE` (`moviepilot-live` or `moviepilot-lab`), prints the account it is about to change, and asks before it changes the live one. Plain `aws` commands do not ask: check the profile first.

**Once, to set up the live site** (signed in with `aws login --profile moviepilot-live`, as a user who may create IAM roles):

```bash
export AWS_PROFILE=moviepilot-live AWS_REGION=us-east-1
# The budget, the topic that emails alerts (confirm the email AWS sends) and GitHub's sign-in.
aws cloudformation deploy --stack-name moviepilot-account --template-file infra/aws/account.yaml \
  --tags Project=moviepilot --parameter-overrides AlertEmail=<your email>
# The account's first call to Claude, as an administrator: it may have to accept the model's offer,
# which the site's own role may not. In the console: Bedrock, Playground, Claude Haiku 4.5.
infra/aws/put-secrets.sh      # SSM parameters: generates passwords, asks for the domain and keys
stack() {  # Parameters not named keep their value.
  aws cloudformation deploy --stack-name moviepilot --template-file infra/aws/moviepilot.yaml \
    --capabilities CAPABILITY_NAMED_IAM --tags Project=moviepilot --parameter-overrides "$@"
}
stack Environment=live
infra/aws/push-local-db.sh    # optional: the local database becomes the newest backup
infra/aws/release.sh          # images, release files, deploy (needs Docker buildx)
# The certificate: the stack waits until you add the validation CNAME (aws acm describe-certificate
# --certificate-arn <CertificateArn output> shows it) where the DNS is.
stack Edge=certificate
stack Edge=preview            # CloudFront at its own address (the DistributionDomain output), to test
infra/aws/release.sh          # again: now it also uploads the UI to the web bucket
stack Edge=on CreateOmdbLambda=true   # the site's own domain, and the OMDB job
```

Then: a CNAME record for the domain → the `DistributionDomain` output (keep the certificate's validation record: ACM renews with it); `https://<domain>` in the Google client's JavaScript origins; the GitHub repository variable `AWS_DEPLOY_ROLE_ARN` = the `DeployRoleArn` output. With the site deployed, stop running the OMDB job locally: the Lambda uses the same key's daily calls.

**A lab** needs only the `moviepilot` stack, with `Environment=lab`: no alarms, no budget, and Bedrock through an API key (`put-secrets.sh` asks for it). Leave out the domain and the OMDB job, which would use up the live site's daily calls. Then `AWS_PROFILE=moviepilot-lab infra/aws/release.sh` deploys the branch you are on.

**Once a month:** `AWS_PROFILE=moviepilot-live infra/aws/monthly.sh` (about 5 minutes without the site). It proves that the newest backup can be restored, installs the operating system's updates, restarts and waits for the site. Then run Actions → Deploy → Run workflow (images on updated base images), and look at the bill and at whether Bedrock has announced an end for the Claude model.

**Alerts by email** (live): a service down for 15 minutes, the instance silent for about 25, a disk over 80 % full, no backup for 5 hours, many 5xx answers from CloudFront, a failed OMDB run, and the budget at 50, 80 and 100 %. When the month's budget is used up, AWS takes Bedrock away from the site: the AI features stop, the rest works. To give it back, detach the policy `moviepilot-no-bedrock` from the role `moviepilot-bedrock`.

**Day to day:**
- Which commit is live: the site's **Status** page shows it, linked to GitHub ("local build" when built locally).
- A stopped instance: `aws ec2 start-instances --instance-ids <InstanceId>`; the site is back within a minute, with no other step. (The course account stops the lab's several times a day.)
- A shell on the instance: `aws ssm start-session --target <InstanceId>` (needs the Session Manager plugin). The app is in `/opt/moviepilot`; logs are in CloudWatch (`/moviepilot/app`) and `journalctl -u moviepilot`.
- The daily AI limits: SSM parameters `/moviepilot/ASKS_PER_DAY` and `/moviepilot/EXPLANATIONS_PER_DAY` replace the defaults in `compose.yaml` at the next deploy.
- Backups go to `s3://<BucketName>/backups/` at boot, before each deploy and every 2 hours, kept 14 days; the first of each month also to `monthly/`, kept a year. On the instance: `sudo bash /opt/moviepilot/infra/aws/ec2/restore.sh --check` restores the newest into a scratch database and compares row counts; without `--check` it replaces the live database (optionally a named backup: `restore.sh backups/<file>.dump`).
- Changed a secret: `infra/aws/put-secrets.sh --replace NAME`, then deploy again (Actions → Deploy → Run workflow). `ORIGIN_SECRET` is also copied into the CloudFront distribution, and CloudFormation reads it again only when the distribution itself changes; until both have the new value, `/api` answers `403 forbidden_origin`. Change it only if it leaked. Database passwords are refused: Postgres keeps the old one. To change one, run `ALTER ROLE <role> PASSWORD '<new>'` in the database first (`docker compose exec postgres psql -U postgres` on the instance), then set the same value with `aws ssm put-parameter --overwrite`, then deploy.
- Postgres warns `collation version mismatch` (the image moved to a newer Debian release, so text sorts differently): back up with `sudo bash /opt/moviepilot/infra/aws/ec2/backup.sh collation`, then run `sudo docker exec -i moviepilot-postgres-1 psql -U postgres -X -f - < /opt/moviepilot/infra/postgres/refresh-collation.sql`. Locally the same with `docker compose exec -T postgres psql -U postgres -X -f - < infra/postgres/refresh-collation.sql`. The image in `compose.yaml` is pinned to a pgvector version and a Debian release so this happens only when someone changes the pin.
- A bad release: images tagged `latest` have already moved, so the next boot would pull them too. Roll back by reverting the change on `main`; the revert deploys like any merge. Every image is also tagged with its commit, in ECR.
- A new instance through the stack (a new AMI or zone) would fail, because the data volume is still attached to the old one. Stop the instance, detach `moviepilot-data`, then update the stack; the new instance restores from the volume, or from S3 if the volume is new.

## Develop
Needs [uv](https://docs.astral.sh/uv/) and Node 26. Docker must be running for the Python tests.

```bash
uv sync --all-packages
uv run pytest
uv run ruff check . && uv run ruff format --check .
uv run scripts/export_contracts.py   # after an API change
scripts/new_migration.sh catalog "add movies"   # after a model change; review the file
```

```bash
cd web
npm ci
npm run dev    # hot reload; API calls go to the running compose stack
npm run lint && npm test && npm run build
```

The main flow end to end (Playwright), as CI runs it: `scripts/e2e.sh`. It starts a separate test stack on port 8081 (`compose.e2e.yaml`: made-up movies, fake Google sign-in, Claude and embeddings, its own database), runs the tests and removes the stack; `KEEP=1` keeps it to look around. Your stack on 8080 is not touched.

## Layout
| Path | What |
|---|---|
| `services/<name>` | One FastAPI service: code, tests and migrations |
| `jobs/omdb-enricher` | Gets scores from OMDB through catalog's API |
| `libs/common` | Setup shared by the services; no business logic |
| `contracts/openapi` | Committed API contracts, exported from the code |
| `web` | React UI, and the Caddy config that serves it and the APIs locally (CloudFront does in production) |
| `e2e` | The Playwright end-to-end test, its made-up movies and settings |
| `infra/postgres` | Creates one role and schema per service on first start |
| `infra/aws` | The CloudFormation templates (the site; the live account's budget and alerts), the scripts that run on EC2, and release, setup and monthly scripts |
