"""The training command, on a small MovieLens-shaped zip: no dataset needed."""

import zipfile

import numpy as np
import pytest
from sqlalchemy.orm import Session

from recommender.mf import load_model
from recommender.models import DIMENSIONS
from recommender.train import (
    FIRST,
    HOLDOUT_MIN,
    Ratings,
    beats_v1,
    holdout_cases,
    read_movielens,
    run,
    split_users,
    whole_stars,
)

MOVIES = list(range(500, 560))  # TMDB ids in the catalog


def write_zip(path, ratings: list[tuple[int, int, float, int]], links: dict[int, int | None]):
    """`ratings`: (MovieLens user, MovieLens movie, stars, time); `links`: MovieLens id → TMDB."""
    with zipfile.ZipFile(path, "w") as files:
        files.writestr(
            "ml-32m/links.csv",
            "movieId,imdbId,tmdbId\n"
            + "".join(f"{m},0,{'' if t is None else t}\n" for m, t in links.items()),
        )
        files.writestr(
            "ml-32m/ratings.csv",
            "userId,movieId,rating,timestamp\n"
            + "".join(f"{u},{m},{s},{t}\n" for u, m, s, t in ratings),
        )
    return path


def test_read_movielens_keeps_catalog_movies_by_their_tmdb_id(tmp_path):
    links = {1: 500, 2: 501, 3: 999, 4: None, 5: 500}  # 5 is a second MovieLens id for 500
    ratings = [
        (7, 1, 4.0, 10),
        (7, 2, 2.5, 5),
        (7, 3, 5.0, 1),  # not in the catalog
        (7, 4, 5.0, 2),  # no TMDB id
        (7, 5, 1.0, 20),  # the same movie again, later: kept
        (8, 2, 3.0, 1),
    ]
    read = read_movielens(write_zip(tmp_path / "ml.zip", ratings, links), {500, 501})
    assert list(zip(read.users, read.movies, read.stars, read.times, strict=True)) == [
        (7, 501, 2.5, 5),
        (7, 500, 1.0, 20),
        (8, 501, 3.0, 1),
    ]


def test_split_users_puts_each_user_in_one_part_the_same_each_time():
    users = np.arange(1, 1001)
    parts = split_users(np.repeat(users, 3))
    assert sum(len(p) for p in parts.values()) == 1000
    assert len(parts["train"]) == 800 and len(parts["test"]) == 100
    assert not set(parts["train"]) & set(parts["test"])
    assert all(np.array_equal(parts[k], split_users(users)[k]) for k in parts)


def test_half_stars_become_whole_stars():
    stars = np.array([0.5, 1.0, 2.5, 3.5, 4.5, 5.0])
    assert whole_stars(stars).tolist() == [1, 1, 3, 4, 5, 5]


def test_holdout_folds_in_the_earliest_ratings_and_predicts_the_rest():
    count = HOLDOUT_MIN + 2
    ratings = Ratings(
        users=np.array([1] * count + [2] * (HOLDOUT_MIN - 1)),
        movies=np.arange(count + HOLDOUT_MIN - 1),
        stars=np.full(count + HOLDOUT_MIN - 1, 3.5),
        times=np.arange(count + HOLDOUT_MIN - 1),
    )
    (case,) = holdout_cases(ratings, np.array([1, 2]))  # User 2 has too few ratings.
    assert list(case.folded) == list(range(count // 2))
    assert set(case.folded.values()) == {4}
    assert list(case.later) == list(range(count // 2, count))
    (first,) = holdout_cases(ratings, np.array([1]), FIRST)
    assert len(first.folded) == FIRST and len(first.later) == count - FIRST


def report(v2_rmse, v2_p10, predicted_rmse=0.9, predicted_p10=0.1, similarity_p10=0.1):
    return {
        "collaborative": {"rmse": v2_rmse, "precision_at_10": v2_p10},
        "predicted": {"rmse": predicted_rmse, "precision_at_10": predicted_p10},
        "similarity": {"rmse": None, "precision_at_10": similarity_p10},
    }


@pytest.mark.parametrize(
    ("result", "wins"),
    [
        (report(0.8, 0.2), True),
        (report(0.95, 0.2), False),  # worse RMSE
        (report(0.8, 0.1), False),  # precision only equal
        (report(0.8, 0.2, similarity_p10=0.3), False),  # similarity ranks better
    ],
)
def test_v2_must_beat_v1_on_both_metrics(result, wins):
    assert beats_v1(result) is wins


@pytest.fixture
def taste_groups(tmp_path, add_movies, engine):
    """Movies whose vectors say nothing about who likes them, and 400 MovieLens users in two
    groups: one loves the even TMDB ids and dislikes the odd ones, the other the reverse. Only
    other users' ratings can teach that, so v2 should beat v1."""
    rng = np.random.default_rng(3)
    vectors = {}
    for tmdb_id in MOVIES:
        vector = rng.normal(size=DIMENSIONS)
        vectors[tmdb_id] = (vector / np.linalg.norm(vector)).astype(np.float32)
    add_movies(vectors)
    ratings = []
    for user in range(1, 401):
        group = user % 2
        for time, movie in enumerate(rng.choice(MOVIES, size=30, replace=False)):
            loved = movie % 2 == group
            stars = np.clip(rng.normal(4.5 if loved else 1.5, 0.4), 0.5, 5)
            ratings.append((user, movie + 10_000, round(float(stars) * 2) / 2, time))
    links = {movie + 10_000: movie for movie in MOVIES}
    return write_zip(tmp_path / "ml.zip", ratings, links)


def test_v2_is_saved_when_it_beats_v1(taste_groups, engine, tmp_path):
    out = tmp_path / "models" / "collaborative.npz"
    with Session(engine) as session:
        result = run(session, taste_groups, out, factors=4, regularization=0.05, iterations=8)
    half = result["half"]
    assert result["beats_v1"]
    assert half["users"] == 40  # the test tenth
    assert half["collaborative"]["rmse"] < half["predicted"]["rmse"]
    assert half["collaborative"]["precision_at_10"] > half["predicted"]["precision_at_10"]
    assert result[f"first_{FIRST}"]["users"] == 40
    model = load_model(out)
    assert model is not None and model.version.startswith("v2-mf-")
    assert set(model.tmdb_ids.tolist()) == set(MOVIES)


def test_validation_runs_and_losing_models_are_never_saved(
    taste_groups, engine, tmp_path, monkeypatch
):
    out = tmp_path / "collaborative.npz"
    with Session(engine) as session:
        run(session, taste_groups, out, factors=4, regularization=0.05, iterations=3,
            split="validation")  # fmt: skip
        assert not out.exists()
        monkeypatch.setattr("recommender.train.beats_v1", lambda report: False)
        result = run(session, taste_groups, out, factors=4, regularization=0.05, iterations=3)
    assert result["beats_v1"] is False
    assert not out.exists()
