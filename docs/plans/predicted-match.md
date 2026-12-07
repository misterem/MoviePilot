# Plan: match % as a predicted rating, with a toggle (follow-up to recommender v1)

**Problem:** match % is a movie's rank in the whole catalog. "For you" shows the best 50 of about 5,000 movies, so every card says 98 or 99 %.

**Change:** a second way to score movies, "predicted rating": match % says how much the user is likely to enjoy the movie, predicted from the movies they rated that are most like it. The first way, "similarity" (rank in the catalog), stays. A toggle on "For you" picks which one the user sees, predicted rating by default. Recommender v2 (feature 8) adds a third.

| Choice | Chosen | Alternatives |
|---|---|---|
| Prediction | The 10 rated movies most similar to the movie (centered cosine, only positive similarity). Predicted stars = their stars averaged, weighted by similarity, pulled towards the user's average stars when the neighbours are weak (shrinkage 0.05). Tuned on the user's 51 ratings, each predicted from the others: off by 0.74 stars on average, against 0.86 for always the average | Profile cosine rescaled (still bunched up); matrix factorization (feature 8) |
| Match % | 1 + 98 × (predicted stars − 1) / 4: 5 ★ → 99, 3 ★ → 50, 1 ★ → 1 | Percentile within the list |
| A rated movie's match | Predicted from the other rated movies, not from its own rating | Its own stars (says nothing new) |
| List order | Predicted stars, best first; equal predictions by similarity to the profile, then by id | Profile similarity (then % would not go down the list) |
| Speed | The recompute keeps the catalog's centered vectors in memory, reloaded when the embed job changes them; similarities are one matrix product | Postgres per rated movie (50 queries) |


## The toggle

| Choice | Chosen | Alternatives |
|---|---|---|
| What it changes | The whole "For you" list (which movies, their order, their %) and the movie page's match | Only the number on one list |
| Stored | Each recompute stores every method's list: a `method` column in `recommendations`, part of its key | Computing the other method on request (slower, two code paths) |
| API | `?method=predicted\|similarity` on the list and the movie match, `predicted` when left out; the response says which | A separate endpoint per method |
| Lists stored before the change | Rebuilt when the recommender starts, for any user missing a method | Waiting for the user's next rating |
| Where the choice is kept | The browser (localStorage) | An account setting (needs a users-ratings change) |
| Default | Predicted rating | Similarity |
| A list missing for a method | 503 "not ready", so the page offers to try again | An empty list (the page would say every movie is rated) |

**Known limit:** a user whose ratings are all the same, e.g. all 5 stars, is predicted that rating for every movie, so every predicted match is the same. The similarity list still ranks them. Recommender v2 learns from other users' ratings too.

## Steps
1. `taste.predicted_stars` and `predicted_percentages`, tests first.
2. Recompute uses them; rank by prediction; vectors cached in memory.
3. Spec (match % definition).
4. Run locally: the user's list before and after.
5. Both methods stored; `method` on the API and contract; rebuild at start.
6. The toggle on "For you"; the movie page follows it.
7. Spec: both methods.
