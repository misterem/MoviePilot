# Plan: match % as a predicted rating (follow-up to recommender v1)

**Problem:** match % is a movie's rank in the whole catalog. "For you" shows the best 50 of about 5,000 movies, so every card says 98 or 99 %.

**Change:** match % says how much the user is likely to enjoy the movie, predicted from the movies they rated that are most like it.

| Choice | Chosen | Alternatives |
|---|---|---|
| Prediction | The 10 rated movies most similar to the movie (centered cosine, only positive similarity). Predicted stars = their stars averaged, weighted by similarity, pulled towards the user's average stars when the neighbours are weak (shrinkage 0.05). Tuned on the user's 51 ratings, each predicted from the others: off by 0.74 stars on average, against 0.86 for always the average | Profile cosine rescaled (still bunched up); matrix factorization (feature 8) |
| Match % | 1 + 98 × (predicted stars − 1) / 4: 5 ★ → 99, 3 ★ → 50, 1 ★ → 1 | Percentile within the list |
| A rated movie's match | Predicted from the other rated movies, not from its own rating | Its own stars (says nothing new) |
| List order | Predicted stars, best first; equal predictions by similarity to the profile, then by id | Profile similarity (then % would not go down the list) |
| Speed | The recompute keeps the catalog's centered vectors in memory, reloaded when the embed job changes them; similarities are one matrix product | Postgres per rated movie (50 queries) |

The API and its fields do not change. Feature 8 can replace the prediction behind the same number.

## Steps
1. `taste.predicted_stars` and the new `match_percentages`, tests first.
2. Recompute uses them; rank by prediction; vectors cached in memory.
3. Spec (match % definition), contract unchanged.
4. Run locally: the user's list before and after.
