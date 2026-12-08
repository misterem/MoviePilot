# Plan: Recommender v2 (roadmap feature 8)

**Goal:** a third way to score movies, "collaborative": matrix factorization trained offline on MovieLens 32M, with a new user folded in from their ratings. It is compared with v1 on a MovieLens holdout and used only if it beats v1. The API gains only a new `?method=` value.

**Out:** the ai service and "Why you'll like it" (feature 6), the agent (feature 7), more or newer movies.

## Data (measured)
- MovieLens 32M: 32.0 M ratings by 201 k users. All 5,000 catalog movies are in it, with 25.9 M ratings (81 %).
- Ratings per catalog movie: median 1,693; 63 movies have 20 or fewer (the fewest: 1).

## Choices

| Choice | Chosen | Alternatives |
|---|---|---|
| Model | Rating = average + user bias + movie bias + user factors · movie factors, trained by alternating least squares (ALS) in NumPy, about 100 lines | Surprise's SVD (old, slow on 32 M ratings); `implicit` (for clicks, not stars); PyTorch (a large dependency) |
| Training data | MovieLens ratings of catalog movies only | All 84 k movies (more work; our users rate only catalog movies) |
| Size | Factors and regularization chosen on validation users (a separate 10 %). Model file about 1.5 MB | |
| A new user (fold-in) | The same step as training: with the movie factors fixed, solve the user's factors and bias from their stars (a few ms). Our 1–5 stars are a subset of MovieLens' 0.5–5, used as they are | Retraining with the user (hours) |
| Match % | Predicted stars clipped to 1–5, then the same scale as "predicted": 5 ★ → 99, 3 ★ → 50, 1 ★ → 1 | |
| A rated movie's match | Predicted without its own rating (leave-one-out, in closed form) | Its own stars |
| Thin movies | Under 20 MovieLens ratings: the movie's v1 "predicted" stars instead | Biases only (not personal) |
| Holdout | 10 % of MovieLens users, never trained on. Each with ≥ 20 catalog ratings: the earliest half (by time) folded in, rounded to whole stars like ours, the rest predicted. Also reported: only the first 10 folded in (our minimum) | A random split of ratings (users then are not new) |
| Metrics | RMSE on the predicted ratings; precision@10: of the 10 best catalog movies not folded in, how many the user rated ≥ 4 later | |
| v1 on the same holdout | Both v1 methods with the same code as the service, from the stored Titan vectors (similarity: precision only) | |
| Rule | The training command saves the model only if v2 has a lower RMSE than v1 "predicted" and a higher precision@10 than both v1 methods | Deciding by hand |
| Model file | `data/models/collaborative.npz` locally (not in git), mounted read-only into the recommender. In production S3 `models/`, uploaded by `infra/aws/put-model.sh`; boot and deploy copy it to the instance (the instance role can already read the bucket) | Inside the image (rebuilt for each model); loaded from S3 by the container (needs credentials in it) |
| Missing or broken file | The recommender starts and logs it; v1 works as before; `?method=collaborative` answers 503 `model_missing`. A failed copy from S3 does not stop the boot | |
| New model file | Lists are rebuilt when the recommender starts, for users missing the method or whose list came from another model version | |
| API | `?method=collaborative`; `model_version` names the model | A new endpoint |
| Default method | `collaborative` when the model is loaded, else `predicted`; the response says which | Keeping `predicted` as the API default |
| UI | A third button on the For you toggle, same format; when the model is missing it is hidden and the default is used | |

## Steps
1. Fold-in and prediction math, tests first.
2. Training and holdout comparison command (`docker compose run --rm train`), tests on small fixture data.
3. Recompute stores the third list; `method` default; `model_missing`; rebuild at start.
4. Model file: compose mount, S3 copy at boot and deploy, upload script.
5. The third button on For you.
6. Train for real, compare, record the numbers here.
7. Run it locally (a separate compose project on port 8081), with the model missing as the failure case.
8. Contract, spec, roadmap, README.

## Results
Validation (18,711 users, half folded in; RMSE / precision@10): 64 factors with regularization 0.05: 0.827 / 0.105; 32 factors: 0.830 / 0.099; 64 factors with 0.1: 0.852 / 0.068 (loses to v1 similarity). Chosen: 64 factors, 0.05, 15 passes.

Test (18,743 users), saved as `v2-mf-20261208-cca946aa`:

| | Half: RMSE | Half: p@10 | First 10: RMSE | First 10: p@10 |
|---|---|---|---|---|
| v2 collaborative | **0.827** | **0.105** | **0.932** | **0.147** |
| v1 predicted | 1.008 | 0.022 | 1.156 | 0.024 |
| v1 similarity | | 0.067 | | 0.090 |
| User's average | 1.011 | | 1.131 | |
| Most-rated movies | | 0.149 | | 0.279 |

Training took about 30 minutes and the whole run about 42, with a peak of about 2 GB. Known limit: the most-rated movies beat v2 on precision@10, since MovieLens users mostly rate popular films.

## Rate feed and movie page (added after the first review of the PR)
- The movie page gets the same three buttons as For you, sharing one remembered choice. A blend of the three was rejected: similarity is a rank, the other two are stars, and a blend would be a method the holdout never tested.
- The rate feed was tested by simulating onboarding (`recommender.feed_compare`) on 1,000 test users: 5 movies at a time, a movie counts as seen if the user rated it in MovieLens, until 10 ratings.

| Feed | Asked before 10 ratings (median / mean) | Reached 10 within 300 | Then v2 RMSE | Then v2 p@10 |
|---|---|---|---|---|
| v1: popular, unlike the movies answered | 80 / 123 | 799 | 0.959 | 0.137 |
| v2: popular + most unsure | 130 / 156 | 719 | 0.925 | 0.200 |
| **v2: popular + highest predicted stars** | **45 / 106** | **808** | 0.957 | 0.034 |

Chosen: highest predicted stars, the user's choice. It fails the precision@10 part of the rule set before the run, mostly because it asks about the movies that count as hits, which then leave the list. The unsure feed was removed. The validation run (2,000 users, v1 and popularity only) was stopped early to save time; the weight (1) was not tuned. The feed was chosen on the test users themselves, so these numbers are not a held-out estimate.

## Review fixes
- The model file is read only when the recommender starts (it used to be re-read when the file changed), and `boot.sh` restarts the recommender when the copy from S3 changed it, as deploy does: otherwise the default could move to a new model before its lists were built.
- The movie page shows no number when another method's request fails, instead of the previous method's.
- A model file whose arrays do not fit together (lengths, sorted ids, finite numbers) counts as missing.

