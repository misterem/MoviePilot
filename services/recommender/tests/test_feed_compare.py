"""The rate feed comparison, on the small MovieLens-shaped zip of the train tests."""

import numpy as np
from sqlalchemy.orm import Session

from recommender import train
from recommender.feed_compare import RATINGS_FOR_A_LIST, onboard, run
from recommender.mf import load_model

from .test_train import taste_groups  # noqa: F401  (a fixture)


def test_onboarding_asks_until_ten_ratings():
    rng = np.random.default_rng(0)
    order = np.arange(1, 41)
    raw = rng.normal(size=(40, 8))
    vectors = {int(m): v / np.linalg.norm(v) for m, v in zip(order, raw, strict=True)}
    seen = {int(m): 4.5 for m in order[::2]}  # Seen every other movie.
    rated, asked = onboard(seen, order, vectors, None, 0)
    assert len(rated) >= RATINGS_FOR_A_LIST
    assert set(rated) <= set(seen)
    assert set(rated.values()) == {5}  # Whole stars, as our users give them.
    assert asked >= len(rated)


def test_onboarding_stops_when_nothing_is_left():
    order = np.arange(1, 6)
    vectors = {int(m): np.eye(8)[m] for m in order}
    rated, asked = onboard({1: 3.0}, order, vectors, None, 0)
    assert rated == {1: 3} and asked == 5


def test_the_comparison_reports_each_feed(taste_groups, engine, tmp_path):  # noqa: F811
    out = tmp_path / "collaborative.npz"
    with Session(engine) as session:
        train.run(session, taste_groups, out, factors=4, regularization=0.05, iterations=5)
        report = run(
            session,
            str(taste_groups),
            load_model(out),
            weights=[None, 1],
            split="test",
            users=40,
        )
    assert report["users"] == 40
    for feed in ("v1", "v2 weight 1"):
        assert report[feed]["reached_a_list"] == 40
        assert report[feed]["asked_mean"] >= RATINGS_FOR_A_LIST
        assert report[feed]["collaborative"]["rmse"] is not None
