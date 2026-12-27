# Plan: move MoviePilot to its own AWS account

Status: **approved on 2026-12-25, switched on 2026-12-27.** The site runs in its own account; what is left is merging this branch (4.8) and phase 5. The course deployment is stopped and kept as the way back. Facts and prices checked on 2026-12-25.

**Goal:** the site runs all the time, at the same address, in an AWS account you own, for at most $30 a month. All users, ratings and watchlists move with it.

**Out:** new features, a change of architecture, setting up the test lab (only prepared for, see [Two accounts, one routine](#two-accounts-one-routine)), the move to a newer Claude model (a follow-up, see [Later](#later)).

**A failure would be:** losing ratings, a surprise bill, or a site that stops and nobody notices.

## Decided
| Question | Decision |
|---|---|
| Account | The account made with AWS's new simplified sign-up on 2026-12-27, **upgraded to the paid plan and with advanced features activated** (it starts limited to one Region, on the free plan, in an organization run by AWS). Chosen over a second, classic account because the sign-up credits are given once per customer. The price: an organization of three accounts instead of one, and no way back |
| Address | The same one, moved at the end |
| Data | Everything: users, ratings, watchlists, catalog, scores, embeddings |
| Budget | $30 a month in total |
| Bedrock sign-in | An IAM role with temporary credentials, no API key |
| Course deployment | Review is done. Untouched as the way back for 2 weeks after the switch, then available as a **test lab** until the course ends. Deleted only with your explicit OK |

## Two accounts, one routine
Your account is **live**. The course account is the **lab**, for trying features without paying for the experiments. To keep this from becoming two systems to look after:

1. **`main` is the live site.** A merge deploys there and nowhere else. Nothing deploys to the lab by itself.
2. **Local first, lab only if needed.** Most features, AI ones included, are built and tested on your computer with the course account's Bedrock access. The lab is only for what needs real AWS.
3. **One code base.** No lab branch and no lab copy of any file. One template parameter, `Environment` (`live` or `lab`), holds every difference in the site. The budget and alert emails are a small second template that only the live account gets.
4. **The account is always named.** Two CLI profiles, `moviepilot-live` and `moviepilot-lab`. Scripts refuse to run without one and print which site they will change; for live they also ask you to confirm.
5. **The lab may break or be thrown away.** No real users' data, no alarms, no backups to care about, nothing the live site needs.

| Working on a feature | |
|---|---|
| 1 | Branch, build and test locally |
| 2 | Only if it needs real AWS: start the lab's instance, run `release.sh` from the branch with the lab profile |
| 3 | Note what one use costs. An expensive feature gets its own daily cap |
| 4 | PR, review, merge: live |

**The lab is not set up during the move.** The course deployment is left alone, and the first feature that needs the lab pays for its set-up (about one stack update, below). If no feature does, it is never built. **If it ever costs more time than it saves, delete it:** the live site does not notice.

Set-up, when needed, and not before the 2 weeks are over:
- update the course stack from `main` with `Environment=lab`: own CloudFront address without the site's name, no OMDB job (it would spend the live site's daily limit), no alarms or budget;
- delete the users and their ratings from its database, and sign in as a test user; you add its address to the Google client;
- the course's scheduled stops stay as they are.

**Before the first expensive experiment, ask the course staff whether that is fine:** the account is shared and the review is over. Its limits on instance sizes and Bedrock models still apply, so a feature outside them must be tested in your own account.

## Approaches
| | How | Why (not) |
|---|---|---|
| **A. Same template, new stack (chosen)** | Create the stack in the new account, test it on CloudFront's own address, then move the name | Everything is already described in one template and tested; the old site stays as it is until the switch |
| B. Managed services (ECS, RDS) | Rebuild | Costs more and is a rewrite, with no gain at this traffic |
| C. Transfer the existing resources | – | Not possible: EC2 instances and CloudFront distributions cannot change accounts |

## Cost
us-east-1, 730 hours a month, before tax.

| Item | Until the end of 2027 | From 2028 |
|---|---|---|
| `t4g.small`, $0.0168/h | **$0** (free trial, 750 h a month for every customer, until 2027-12-31) | $12.26 |
| Disks, 26 GB gp3 at $0.08 | $2.08 | $2.08 |
| Public IPv4, $0.005/h | $3.65 | $3.65 |
| ECR (~2.7 GB), S3 backups (~9 GB), logs | under $1 | under $1 |
| CloudFront, certificate, Lambda, 10 alarms, budgets | free tier | free tier |
| **Hosting** | **about $6–7** | **about $19** |
| AI, capped (below) | up to about $10 | up to about $10 |
| **Most it should cost** | **about $17** | **about $29** |

- **Credits: $100, and $20 for each of up to five small activities,** which must be done before the advanced features are activated. Credits earned stay after that. AWS pages disagree on whether they last 6 or 12 months: read the date in AWS Settings.
- **Savings Plan: not now.** It would discount only the instance, which is free until 2028. Then a 1-year plan with nothing upfront is $0.0105/h, about $4.60 a month less.
- A smaller instance or disk is not worth it: 2 GB of memory is already tight, and disks save cents.

## What the current setup ties to the course account
| Today | In the new account |
|---|---|
| Account ids and bucket names come from `AWS::AccountId` | No change |
| GitHub's OIDC provider already existed there, so the template only refers to it | The template creates it when `Environment=live`, or the deploy role is useless |
| Lambda with `ReservedConcurrentExecutions: 1` | **Would fail:** 100 must stay unreserved, and new accounts often start with a limit of 10. Remove it. Runs cannot overlap (15 min at most, hours apart, no retries), and catalog counts calls atomically |
| Bedrock API key, because the course policy blocks Titan | A role that may call only Haiku 4.5 and Titan |
| Metadata hop limit 1 keeps containers off the instance role | Keep it. That role reads every secret, so containers must not have it |
| Caddy on 80/443 as the old way back (its removal was agreed for 2026-12-15, not done) | Never deployed there: no open 80/443, no `web` image. Caddy stays the local front |
| Live OMDB schedule every 6 h, template every hour | Every 6 h in the template. Hourly made up for the stops |
| Texts and comments about the shared account and its stops | Removed from template, scripts, README, spec |
| Pinned AMI | The newest Amazon Linux 2023 ARM image, pinned again |
| CloudFront prefix list id, zone `us-east-1a` | The list is AWS's own, same id. `t4g.small` is missing in one zone and zone names differ per account: check first |
| The scripts use the CLI's default profile, which **is the course account** | They refuse to run unless `AWS_PROFILE` is set, print which account they will change, and ask before changing live |

## Design of the changes
One branch, `feat/own-aws`, **not merged until switch day**: a merge deploys to whichever account GitHub points at, and until the switch that is the course one, which must stay as it is.

1. **Bedrock role.** `moviepilot-bedrock` allows `bedrock:InvokeModel` on Haiku 4.5 (through its US inference profile only) and on Titan V2. Claude is called on the `bedrock-runtime` endpoint: the new account may not use it on `bedrock-mantle` ("not available for this account", tested on 2026-12-27), and the course key works on both. The instance role may assume it. A timer on the instance renews one-hour credentials every 20 minutes into a file on the RAM disk, mounted read-only into `ai` and `embed` only. Their AWS config, on the data disk, reads it with `credential_process`, which the SDK runs again before the credentials expire. **If a Bedrock API key is set, it is used instead,** as today. So the lab and your computer keep working with the key, and there is no switch to set.
2. **Site-wide AI cap in the ai service,** on top of the per-user limits: a count per UTC day in Postgres, same atomic upsert as today.
   - `ASKS_PER_DAY` **12** (about $0.24) and `EXPLANATIONS_PER_DAY` **80** (about $0.08): about $9.70 a month. That is slightly under the 15 Asks I first mentioned, to leave room for explanations.
   - `ASKS_PER_HOUR` per user goes from 30 to **5**, so one visitor cannot use up the day.
   - Over the limit: `429 daily_limit_reached`; Ask says to come back tomorrow, explanations are left out, everything else works.
   - The per-call costs are averages; check them in Langfuse after two weeks and adjust the numbers (SSM, no code).
3. **Budget** (`infra/aws/account.yaml`, so that it exists before anything that costs money): $30 a month, **credits not counted**, or it would show $0 while they last. Emails at 50, 80 and 100 % and when the forecast passes 100 %. At 100 % it also attaches a deny policy to the Bedrock role. Billing data is hours late, so this is the safety net and the cap above is the real limit. (AWS's new AI budget that blocks Bedrock needs an AWS Organization with a second account; not worth it here.)
4. **`Environment` parameter:** `live` adds the alarms, the Bedrock role and the budget's action on it; `lab` leaves them out. The budget, the alert topic and GitHub's OIDC provider belong to the account, so they are in `account.yaml`.
5. **CloudFront in two steps:** a new `Edge=preview` creates the distribution with its certificate but without the site's name. `Edge=on` adds the name.
6. **Monitoring,** by email through SNS, within the free tier:
   - every 5 minutes the instance checks the four services and reports health and disk use. Alarm if unhealthy for 15 minutes, **silent** for about 25, or a disk passes 80 %;
   - alarm if no backup succeeded for 5 hours or a little more;
   - alarm on CloudFront 5xx errors and on failed OMDB runs.
   - Known gap: a DNS or certificate problem would not be noticed.
7. **Backups:** as today (every 2 h, kept 14 days), plus the first one of each month kept for a year.

Tests first for the cap, the credentials file, the script guard and the template (cfn-lint). Contract, README, spec section 7 and roadmap change in the same PR.

## Bedrock
- **Claude Haiku 4.5** is open to all Bedrock customers, and the endpoint we use needs no use-case form. AWS lists it as active: retirement not before 2026-10-16, no date set, at least 6 months' notice. The February 28, 2027 date applies to Google Cloud only.
- **The catch:** once AWS marks it Legacy, **new customers cannot start using it**, and accounts idle for 15 days may lose it. So the first call is made in phase 1, as soon as the account exists.
- **Titan Text Embeddings V2** is active too. The vectors move with the database, so it is needed only for new movies.
- **Quotas:** documented default for Claude on this endpoint is 2 million input tokens a minute, far more than needed. New accounts can start lower: read the real numbers in phase 1.

## Secrets, model, images, data
- **Secrets are not copied.** Every admin of the course account can read them, so `put-secrets.sh` generates new passwords and signing keys. You type the TMDB, OMDB, Langfuse and Google values, and the domain, into its hidden prompts; nothing is shown. Effect: everybody signs in once more.
- After the course deployment is gone, replace the TMDB, OMDB and Langfuse keys at their providers. The old Bedrock key also belongs to your RAGFlow setup: your decision.
- **Model file** (1.4 MB) and **database** (a 53 MB dump): downloaded with the course profile, checksum noted, uploaded with the new one, local copies deleted afterwards (the dump holds users' emails).
- **Images** are built again from the branch, not copied.

## Steps
**You** = only you can do it. **Me** = I do it, after your approval of that phase.

### Phase 0: before AWS
| # | Who | What |
|---|---|---|
| 0.1 | You | Approve this plan |
| 0.2 | Me | Build the branch, all tests green, open the PR **marked "do not merge"** |
| 0.3 | You | Separate review chat, as usual. No other merges to `main` from here to the end of phase 4 |

### Phase 1: the account
| # | Who | What |
|---|---|---|
| 1.1 | You | In this order: earn the extra credits (at most $100), upgrade to the paid plan, activate advanced features. The last two **cannot be undone** |
| 1.2 | You | Management account: a root password, two MFA devices, no root access keys. In its Organizations console, take the statement `UsEast1Partitional` out of the policy `AdvancedModeRegionRestrictionSecurityControlPolicy`: it blocks most services in us-east-1. MFA on the login used every day. No IAM user is needed |
| 1.3 | You | `aws login --profile moviepilot-live` (temporary credentials, up to 12 h) |
| 1.4 | Me | Check the profile is a different account from the course; report credits, quotas, zones |
| 1.5 | Me | The `moviepilot-account` stack: budget and email alerts. You give the address when we run it and confirm the email |
| 1.6 | Me | One small call each to Haiku 4.5 and Titan |
| 1.7 | Me | Create an empty test distribution, then delete it. **New accounts are often refused CloudFront until AWS verifies them;** if so, you open a support case. Users report a day or two, sometimes longer |

**Go on only if 1.6 and 1.7 work.**

### Phase 2: the new site, next to the old one
| # | Who | What |
|---|---|---|
| 2.1 | You | Run `put-secrets.sh` with the new profile |
| 2.2 | Me | Create the stack: no Lambda, no CloudFront yet. Change set shown first |
| 2.3 | Me | Copy the newest backup and the model file; run `release.sh` from the branch. The new instance restores the backup by itself: **the first restore test** |
| 2.4 | You | Add the new certificate's validation record on Netlify. **Keep the old one** |
| 2.5 | Me | `Edge=certificate`, then `Edge=preview`, then `release.sh` again: the UI can only be uploaded now that its bucket exists |
| 2.6 | You | Add the preview address to the Google client's JavaScript origins |

Expect one "no backup" alarm email while the site is still empty.

**Until step 4.8, deploy to the new account only with `AWS_PROFILE=moviepilot-live infra/aws/release.sh` from the branch.** Actions → Deploy still goes to the course account, which must stay as it is. The same goes for `monthly.sh`: it checks the site by its name, so it is for after the switch.

The OMDB Lambda stays off: it calls the site by its name, which is still the old site, and both would spend the same daily limit.

### Phase 3: test on the preview address
Me, except signing in:
- the main flow: sign in, rate, For you, Why you'll like it, Ask, watchlist; row counts equal to the backup;
- Bedrock still works after 2 hours (the credentials were renewed);
- the caps: set to 1 for a moment (SSM, then `release.sh`), check the message, set back;
- the budget's cut-off: attach `moviepilot-no-bedrock` to the Bedrock role by hand, see the AI features stop and the rest work, detach it. That AWS attaches it by itself at 100 % is only seen when it happens; the action's status is checked in the console;
- internal paths blocked, a service port not reachable from the internet;
- failures: stop one service and get the alarm email; reboot and the site returns by itself; `restore.sh --check`.

### Phase 4: the switch
At a quiet hour. **Expected: about 20–30 minutes without the API** (the pages load, data does not).

| # | Who | What |
|---|---|---|
| 4.1 | You | The day before, on Netlify: a TXT record named `_` + the site's full name, with the new distribution's address as value. It proves to CloudFront that you own the name and changes nothing for visitors |
| 4.2 | Me | With your OK, in the course account: turn off the OMDB schedule and stop the instance if it runs. It backs up as it stops |
| 4.3 | Me | Copy that last backup, restore it over the test data, compare row counts |
| 4.4 | Me | `update-domain-association`: moves the name to the new distribution. The old one serves until that moment |
| 4.5 | Me | Check the real address before DNS changes. CloudFront picks the site by its name, so visitors should already get the new one |
| 4.6 | You | Netlify: replace the CNAME's target. Netlify can only delete and add, so do both at once: someone who looks in between can miss the site for up to an hour |
| 4.7 | Me | Stack to `Edge=on`, so the template matches; turn on the Lambda; check one run |
| 4.8 | You | Merge the PR, right after I point the GitHub variable `AWS_DEPLOY_ROLE_ARN` at the new role. The merge deploys to the new account |
| 4.9 | You | Sign in on the real address; remove the preview address from the Google client |

### Phase 5: after
| # | Who | What |
|---|---|---|
| 5.1 | Me | Next day: backups, alarms, OMDB count, cost. After two weeks: real AI cost against the caps |
| 5.2 | Me | Walk you through the changes, so you can explain them |
| 5.3 | You | After 2 weeks without trouble, tell me the way back is no longer needed. From then on the course deployment may become the lab |
| 5.4 | You | Before the course ends, tell me. I list exactly what would be deleted, check a fresh restore in the new account, and **delete only after your explicit OK**: stack, both buckets (they outlive the stack, and hold emails), the volume's final snapshot, SSM parameters. Then remove the old certificate record and replace the shared keys |

Until 5.3 nobody deploys to the course account, and its instance stays stopped. After that it runs only while you test. Its disks and IP address cost the course a few dollars a month even when stopped.

## Rollback
| When | How | What is lost |
|---|---|---|
| Phases 1–3 | Delete the new stack | Nothing; the old site was not touched |
| During phase 4 | TXT record and CNAME back to the old distribution, `update-domain-association` from the course account, start the course instance, its schedule on again | Nothing until people use the new site |
| First 2 weeks after phase 4 | The same, plus the newest backup of the new account restored in the course account, and the GitHub variable set back. The old release does not know the newer ai tables, so after the restore, in the course database as `postgres`: `DROP TABLE ai.daily_usage; UPDATE ai.alembic_version SET version_num = 'b3e7a1c9d542';`, then start ai | At most 2 hours of ratings; none if a backup is taken first |
| Later | No return to the course account. A bad release: revert on `main`. Lost data: restore a backup in your account | At most 2 hours of ratings |

## Risks
| Risk | What we do |
|---|---|
| AWS holds back CloudFront or Bedrock on a new account | Tested in phase 1, before anything depends on it. The old site is unaffected |
| A command hits the wrong account | Named profile, no default, scripts that refuse and print the account |
| The two accounts drift apart or get confused | The five rules above; the lab is optional and can be deleted at any time |
| Haiku 4.5 becomes Legacy before we start | First call in phase 1. Otherwise go straight to Haiku 5.5, which has its own access rules on Bedrock |
| A visitor runs up AI cost | Daily cap, lower hourly limit, budget action |
| The instance's hardware fails | AWS moves `t4g` instances to new hardware by default; the site starts by itself |
| The account itself is lost or locked | Two MFA devices on root, one of them kept as a spare. Backups are in the same account: a known limit |

## Running it all the time
**Once a month** (about 5 minutes without the site), as one documented script:
1. `restore.sh --check` against the newest backup.
2. Operating system updates and a reboot. This also tests the start-up path, which the course stops tested daily.
3. Actions → Deploy → Run workflow: rebuilds the images on patched base images.
4. A look at the bill, the alarms and Bedrock's page for Haiku 4.5.

Updates are not automatic on purpose: an unattended reboot that goes wrong would wait for you anyway.

## Later
- Move from Haiku 4.5 to 5.5. The prompts, time limits and token limits need testing again, so it is its own feature. Start when AWS announces Legacy, or earlier.
- Late 2027: the Savings Plan, before the free trial ends.

## What happened on the day (2026-12-27)
- **Claude:** the new account may not use it on `bedrock-mantle`, so the site calls it on `bedrock-runtime` (see the Bedrock role above).
- **Tests on the preview address, all passed:** both daily limits; the no-Bedrock policy attached by hand (AI stops, the rest works); one service stopped (alert email after 15 minutes, all-clear after the fix); the AI still answers after its first one-hour credentials expired (checked after 65 minutes instead of 2 hours); a reboot (back in 53 seconds, same row counts).
- **Data:** the course instance had been off since 2026-12-25, so its shutdown backup was the last state. Restored, same row counts.
- **The name:** moved in about 10 seconds with both distributions on, and visitors reached the new site before the DNS change.

## Not verified
- Whether the budget's deny policy is removed by itself in the next month.

## Sources
- [T4g free trial](https://aws.amazon.com/ec2/faqs/) · prices from the AWS Price List and Savings Plans APIs
- [Account plans](https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/free-tier-plans.html) · [`aws login`](https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-sign-in.html)
- [Moving a name between distributions](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/alternate-domain-names-move-options.html) · [setting up the target](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/alternate-domain-names-move-create-target.html)
- [Haiku 4.5 on Bedrock](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-haiku-4-5.html) · [Legacy rules](https://docs.aws.amazon.com/bedrock/latest/userguide/model-lifecycle.html) · [endpoint, access and quotas](https://platform.claude.com/docs/en/build-with-claude/claude-in-amazon-bedrock)
- [Bedrock API keys](https://docs.aws.amazon.com/bedrock/latest/userguide/api-keys.html) · [`credential_process`](https://docs.aws.amazon.com/sdkref/latest/guide/feature-process-credentials.html) · [blocking Bedrock with a budget](https://docs.aws.amazon.com/cost-management/latest/userguide/budgets-action-block-bedrock.html)
- [Lambda concurrency](https://docs.aws.amazon.com/lambda/latest/dg/configuration-concurrency.html) · [Lambda quotas for new accounts](https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html) · [EC2 recovery](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ec2-instance-recover.html)
- [CloudFront verification on new accounts (user reports)](https://repost.aws/questions/QUHAzHD_-nSjiaAxMw7toQ3A/unable-to-create-cloudfront-distribution-account-must-be-verified)
