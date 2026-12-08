import numpy as np
import pytest

from recommender.mf import (
    MIN_RATINGS,
    Model,
    _rmse,
    fold_in,
    load_model,
    pick_liked,
    predict_catalog,
    ridge,
    save_model,
    train,
)

RNG = np.random.default_rng(7)


def small_model(count: int = 30, factors: int = 4, reg: float = 0.01) -> Model:
    return Model(
        tmdb_ids=np.arange(1, count + 1, dtype=np.int64),
        factors=RNG.normal(0, 0.5, (count, factors)).astype(np.float32),
        biases=RNG.normal(0, 0.3, count).astype(np.float32),
        rating_counts=np.full(count, 1000, dtype=np.int64),
        average=3.5,
        regularization=reg,
        version="test-model",
    )


def stars_of(model: Model, user: np.ndarray, bias: float) -> np.ndarray:
    return model.average + bias + model.biases + model.factors @ user


def test_ridge_solves_a_least_squares_fit_with_a_bias():
    factors = RNG.normal(size=(40, 3))
    targets = factors @ np.array([1.0, -2.0, 0.5]) + 0.7
    weights, bias = ridge(factors, targets, penalty=1e-9)
    assert np.allclose(weights, [1.0, -2.0, 0.5], atol=1e-4)
    assert bias == pytest.approx(0.7, abs=1e-4)


def test_a_larger_penalty_pulls_towards_zero():
    factors = RNG.normal(size=(10, 3))
    targets = factors @ np.array([1.0, 1.0, 1.0]) + 1
    small, _ = ridge(factors, targets, penalty=0.01)
    large, _ = ridge(factors, targets, penalty=100)
    assert np.linalg.norm(large) < np.linalg.norm(small)


def test_fold_in_finds_the_user_behind_their_ratings():
    model = small_model(reg=1e-6)
    user, bias = RNG.normal(0, 0.5, 4), 0.3
    rows = np.arange(20)
    stars = stars_of(model, user, bias)[rows]
    found, found_bias = fold_in(model, rows, stars)
    assert np.allclose(found, user, atol=1e-3)
    assert found_bias == pytest.approx(bias, abs=1e-3)


def test_predict_catalog_predicts_unrated_movies_from_the_folded_in_user():
    model = small_model(reg=1e-6)
    user, bias = RNG.normal(0, 0.3, 4), 0.0
    truth = np.clip(stars_of(model, user, bias), 1, 5)
    ratings = {int(model.tmdb_ids[row]): float(truth[row]) for row in range(15)}
    fallback = np.full(len(model.tmdb_ids), 3.0)
    predicted = predict_catalog(model, model.tmdb_ids, ratings, fallback)
    unrated = slice(15, None)
    assert np.allclose(predicted[unrated], truth[unrated], atol=0.05)


def test_a_rated_movie_is_predicted_without_its_own_rating():
    model = small_model(reg=0.05)
    ratings = {
        int(t): int(s) for t, s in zip(model.tmdb_ids[:12], RNG.integers(1, 6, 12), strict=True)
    }
    fallback = np.full(len(model.tmdb_ids), 3.0)
    first = predict_catalog(model, model.tmdb_ids, ratings, fallback)
    for stars in (1, 5):
        changed = predict_catalog(model, model.tmdb_ids, ratings | {1: stars}, fallback)
        assert changed[0] == pytest.approx(first[0], abs=1e-6)
        # The other movies do learn from it.
        assert not np.allclose(changed[1:], first[1:])


def test_thin_and_unknown_movies_use_the_fallback():
    model = small_model()
    counts = model.rating_counts.copy()
    counts[2] = MIN_RATINGS - 1
    model = model._replace(rating_counts=counts)
    catalog = np.array([1, 2, 3, 999], dtype=np.int64)  # 999 is not in the model
    fallback = np.array([4.1, 4.2, 4.3, 4.4])
    ratings = {1: 5, 2: 4, 4: 2, 5: 1, 6: 3}
    predicted = predict_catalog(model, catalog, ratings, fallback)
    assert predicted[2] == pytest.approx(4.3)
    assert predicted[3] == pytest.approx(4.4)
    assert predicted[0] != pytest.approx(4.1)


def test_without_any_usable_rating_everything_is_the_fallback():
    model = small_model()
    fallback = np.linspace(1, 5, len(model.tmdb_ids))
    predicted = predict_catalog(model, model.tmdb_ids, {999: 5}, fallback)
    assert np.array_equal(predicted, fallback)


def test_predictions_stay_within_one_to_five_stars():
    model = small_model()._replace(biases=np.full(30, 5, dtype=np.float32))
    ratings = {int(t): 5 for t in range(1, 11)}
    predicted = predict_catalog(model, model.tmdb_ids, ratings, np.full(30, 3.0))
    assert predicted.min() >= 1 and predicted.max() <= 5


def test_save_and_load(tmp_path):
    model = small_model()
    path = tmp_path / "model.npz"
    save_model(path, model, {"rmse": 0.8})
    loaded = load_model(path)
    assert loaded.version == "test-model"
    assert loaded.regularization == model.regularization
    assert np.array_equal(loaded.factors, model.factors)
    assert np.array_equal(loaded.tmdb_ids, model.tmdb_ids)


def test_load_model_missing_or_broken(tmp_path):
    assert load_model(tmp_path / "nothing.npz") is None
    broken = tmp_path / "broken.npz"
    broken.write_bytes(b"not a model")
    assert load_model(broken) is None


def test_training_learns_low_rank_ratings():
    users, movies, rank = 300, 40, 3
    user_factors = RNG.normal(0, 0.6, (users, rank))
    movie_factors = RNG.normal(0, 0.6, (movies, rank))
    full = 3.5 + user_factors @ movie_factors.T + RNG.normal(0, 0.05, (users, movies))
    seen = RNG.random((users, movies)) < 0.5
    u, m = np.nonzero(seen)
    model = train(
        u,
        m,
        full[u, m],
        tmdb_ids=np.arange(100, 100 + movies),
        factors=rank,
        regularization=0.01,
        iterations=15,
        seed=1,
    )
    # A new user, not trained on: fold in half of their ratings, predict the rest.
    new_user = RNG.normal(0, 0.6, rank)
    truth = 3.5 + movie_factors @ new_user
    ratings = {100 + i: float(truth[i]) for i in range(0, movies, 2)}
    predicted = predict_catalog(model, model.tmdb_ids, ratings, np.full(movies, 3.5))
    error = np.sqrt(np.mean((predicted[1::2] - np.clip(truth[1::2], 1, 5)) ** 2))
    baseline = np.sqrt(np.mean((np.mean(truth[::2]) - np.clip(truth[1::2], 1, 5)) ** 2))
    assert error < 0.25 < baseline
    assert model.factors.shape == (movies, rank)
    assert np.array_equal(model.rating_counts, seen.sum(axis=0))


def test_the_training_error_in_chunks_is_the_same_as_all_at_once(monkeypatch):
    users, movies = RNG.integers(0, 50, 1000), RNG.integers(0, 30, 1000)
    ratings = RNG.uniform(1, 5, 1000)
    sides = (RNG.normal(size=(50, 4)), RNG.normal(size=50), RNG.normal(size=(30, 4)))
    args = (users, movies, ratings, 3.5, sides[0], sides[1], sides[2], RNG.normal(size=30))
    whole = _rmse(*args)
    monkeypatch.setattr("recommender.mf.CHUNK", 7)
    assert _rmse(*args) == pytest.approx(whole)


def axes_model(rows: list[int], factors: int = 4) -> Model:
    """Movie i (tmdb_id i + 1) is the factor axis rows[i]: alike movies share an axis."""
    matrix = np.zeros((len(rows), factors), dtype=np.float32)
    matrix[np.arange(len(rows)), rows] = 1
    return Model(
        tmdb_ids=np.arange(1, len(rows) + 1, dtype=np.int64),
        factors=matrix,
        biases=np.zeros(len(rows), dtype=np.float32),
        rating_counts=np.full(len(rows), 1000, dtype=np.int64),
        average=3.5,
        regularization=0.05,
        version="axes",
    )


def test_the_liked_feed_asks_first_about_what_the_user_will_likely_rate_highest():
    model = axes_model([0, 0, 1, 0, 1])  # 1 and 2 are liked by the same people, 3 and 5 by others
    ratings = {1: 5, 3: 1}
    # Candidates by popularity: 5 (like 3), 2 (like 1), 4 (like 1).
    picks = pick_liked(model, ratings, np.array([5, 2, 4]), limit=2, weight=1)
    assert picks == [1, 2]


def test_without_a_usable_rating_there_is_no_liked_feed():
    model = axes_model([0, 1])
    assert pick_liked(model, {}, np.array([1, 2]), 2, 1) is None
    assert pick_liked(model, {999: 5}, np.array([1, 2]), 2, 1) is None


@pytest.mark.parametrize(
    "broken",
    [
        {"rating_counts": np.full(29, 1000, dtype=np.int64)},  # one short
        {"tmdb_ids": np.arange(30, 0, -1, dtype=np.int64)},  # not sorted
        {"factors": np.zeros(30, dtype=np.float32)},  # one number per movie, not a row
        {"biases": np.full(30, np.nan, dtype=np.float32)},
        {"average": float("inf")},
    ],
)
def test_a_model_file_that_does_not_fit_together_counts_as_missing(tmp_path, broken):
    path = tmp_path / "model.npz"
    save_model(path, small_model()._replace(**broken), {})
    assert load_model(path) is None
