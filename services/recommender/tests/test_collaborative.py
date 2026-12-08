"""The "collaborative" method (recommender v2), served from a small model file."""

import os

import numpy as np
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from recommender.main import _start_up
from recommender.mf import MIN_RATINGS, Model, save_model
from recommender.models import Recommendation

from .test_recommendations import (
    DANA,
    HORROR,
    LEE,
    ROMANCE,
    SCIFI,
    assert_problem,
    loves_scifi_hates_horror,
    methods_stored,
)

# A romance movie that, in the model, science fiction fans love. Its text says romance, so v1
# cannot know; MovieLens users' ratings can.
CROSSOVER = 205
# A movie with too few MovieLens ratings: it keeps its v1 prediction.
THIN = 210


def genre_model(version: str = "test-v2") -> Model:
    """Three factors, one per kind of movie, as if learned from MovieLens."""
    ids = sorted(SCIFI | ROMANCE | HORROR)
    factors = np.zeros((len(ids), 3), dtype=np.float32)
    for row, tmdb_id in enumerate(ids):
        kind = 0 if tmdb_id in SCIFI or tmdb_id == CROSSOVER else 1 if tmdb_id in ROMANCE else 2
        factors[row, kind] = 1
    counts = np.full(len(ids), 1000, dtype=np.int64)
    counts[ids.index(THIN)] = MIN_RATINGS - 1
    return Model(
        tmdb_ids=np.array(ids, dtype=np.int64),
        factors=factors,
        biases=np.zeros(len(ids), dtype=np.float32),
        rating_counts=counts,
        average=3.0,
        regularization=0.01,
        version=version,
    )


@pytest.fixture
def use_model():
    """Writes a model file where the recommender looks for it."""

    def write(model: Model) -> None:
        path = os.environ["MODEL_PATH"]
        os.makedirs(os.path.dirname(path), exist_ok=True)
        save_model(path, model, {})

    return write


@pytest.fixture
def catalog(add_movies):
    add_movies(SCIFI | ROMANCE | HORROR)


def items(client, method: str | None = None) -> dict:
    query = f"&method={method}" if method else ""
    return client.get(f"/recommendations/{DANA}?limit=100{query}").json()


def test_with_the_model_the_list_is_collaborative_by_default(
    catalog, use_model, recompute, as_user
):
    use_model(genre_model())
    recompute(DANA, loves_scifi_hates_horror())
    body = items(as_user(DANA))
    assert body["method"] == "collaborative"
    assert body["model_version"] == "test-v2"
    ids = [item["tmdb_id"] for item in body["items"]]
    # The unrated science fiction movies and the crossover first, horror last.
    assert set(ids[:7]) == set(SCIFI) - set(loves_scifi_hates_horror()) | {CROSSOVER}
    assert set(ids[-8:]) == set(HORROR) - set(loves_scifi_hates_horror())
    matches = [item["match_pct"] for item in body["items"]]
    assert matches == sorted(matches, reverse=True)
    assert matches[0] > 90 and matches[-1] < 10


def test_collaborative_knows_what_the_movie_text_does_not(catalog, use_model, recompute, as_user):
    use_model(genre_model())
    recompute(DANA, loves_scifi_hates_horror())
    dana = as_user(DANA)
    path = f"/recommendations/{DANA}/movies/{CROSSOVER}"
    assert dana.get(f"{path}?method=collaborative").json()["match_pct"] > 90
    # v1 has nothing to go on: about the user's average (3.4 stars, 60 %).
    assert dana.get(f"{path}?method=predicted").json()["match_pct"] <= 60
    assert dana.get(path).json()["method"] == "collaborative"


def test_a_movie_with_too_few_movielens_ratings_keeps_its_v1_prediction(
    catalog, use_model, recompute, as_user
):
    use_model(genre_model())
    recompute(DANA, loves_scifi_hates_horror())
    dana = as_user(DANA)
    path = f"/recommendations/{DANA}/movies/{THIN}"
    collaborative = dana.get(f"{path}?method=collaborative").json()["match_pct"]
    assert collaborative == dana.get(f"{path}?method=predicted").json()["match_pct"]


def test_each_recompute_stores_three_lists(engine, catalog, use_model, recompute):
    use_model(genre_model())
    recompute(DANA, loves_scifi_hates_horror())
    assert methods_stored(engine, DANA) == {"collaborative", "predicted", "similarity"}


def test_without_the_model_v1_is_the_default(catalog, recompute, as_user, engine):
    recompute(DANA, loves_scifi_hates_horror())
    dana = as_user(DANA)
    assert items(dana)["method"] == "predicted"
    assert dana.get(f"/recommendations/{DANA}/movies/100").json()["method"] == "predicted"
    assert methods_stored(engine, DANA) == {"predicted", "similarity"}
    for path in ["", "/movies/100"]:
        response = dana.get(f"/recommendations/{DANA}{path}?method=collaborative")
        assert_problem(response, 503, "model_missing")


def test_a_broken_model_file_is_the_same_as_none(catalog, recompute, as_user):
    path = os.environ["MODEL_PATH"]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as file:
        file.write(b"half a download")
    recompute(DANA, loves_scifi_hates_horror())
    dana = as_user(DANA)
    assert items(dana)["method"] == "predicted"
    assert_problem(dana.get(f"/recommendations/{DANA}?method=collaborative"), 503, "model_missing")


def test_lists_get_the_model_at_start_once_it_arrives(engine, catalog, use_model, recompute):
    recompute(DANA, loves_scifi_hates_horror())
    recompute(LEE, loves_scifi_hates_horror())
    use_model(genre_model())
    _start_up(engine)
    for user in (DANA, LEE):
        assert methods_stored(engine, user) == {"collaborative", "predicted", "similarity"}


def test_lists_from_an_older_model_are_rebuilt_at_start(engine, catalog, use_model, recompute):
    use_model(genre_model("old"))
    recompute(DANA, loves_scifi_hates_horror())
    use_model(genre_model("new"))
    _start_up(engine)
    with Session(engine) as session:
        versions = set(
            session.scalars(
                select(Recommendation.model_version).where(Recommendation.method == "collaborative")
            )
        )
    assert versions == {"new"}


def test_old_collaborative_lists_are_not_served_without_the_model(
    engine, catalog, use_model, recompute, as_user
):
    use_model(genre_model())
    recompute(DANA, loves_scifi_hates_horror())
    os.remove(os.environ["MODEL_PATH"])
    dana = as_user(DANA)
    assert_problem(dana.get(f"/recommendations/{DANA}?method=collaborative"), 503, "model_missing")
    _start_up(engine)  # The old list is dropped.
    assert methods_stored(engine, DANA) == {"predicted", "similarity"}
