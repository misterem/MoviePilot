"""The math of v1, without a database: profile, match % and which movies to ask about."""

import numpy as np
import pytest

from recommender.taste import (
    center,
    pick_to_rate,
    predicted_percentages,
    predicted_ranks,
    predicted_stars,
    similarity_percentages,
    similarity_ranks,
    taste_vector,
)


def unit(*values: float) -> np.ndarray:
    vector = np.array(values, dtype=np.float32)
    return vector / np.linalg.norm(vector)


def test_five_stars_pull_the_profile_towards_a_movie_and_one_star_pushes_it_away():
    liked, disliked = unit(1, 0), unit(0, 1)
    profile = taste_vector([(liked, 5), (disliked, 1)])
    assert profile @ liked > 0
    assert profile @ disliked < 0


def test_stronger_ratings_weigh_more():
    a, b = unit(1, 0), unit(0, 1)
    profile = taste_vector([(a, 5), (b, 4)])
    assert profile @ a > profile @ b


def test_three_stars_are_neutral_next_to_other_ratings():
    a, b = unit(1, 0), unit(0, 1)
    assert np.allclose(taste_vector([(a, 5), (b, 3)]), a)


def test_only_three_star_ratings_give_their_plain_mean():
    a, b = unit(1, 0), unit(0, 1)
    assert np.allclose(taste_vector([(a, 3), (b, 3)]), unit(1, 1))


def test_the_profile_has_length_one():
    profile = taste_vector([(unit(1, 2), 5), (unit(3, 1), 2)])
    assert np.linalg.norm(profile) == pytest.approx(1)


def test_no_profile_without_ratings_or_when_they_cancel_out():
    assert taste_vector([]) is None
    a = unit(1, 0)
    assert taste_vector([(a, 5), (a, 1)]) is None


def test_center_removes_the_common_part_and_keeps_length_one():
    common = np.array([10, 0, 0], dtype=np.float32)
    vectors = np.stack([common + [0, 1, 0], common + [0, -1, 0], common + [0, 0, 1]])
    centered = center(vectors)
    assert np.allclose(np.linalg.norm(centered, axis=1), 1)
    # Without the common part the first two point in opposite directions.
    assert centered[0] @ centered[1] < 0


def test_with_no_answers_the_most_popular_movies_come_first():
    candidates = np.stack([unit(1, 0, 0), unit(0, 1, 0), unit(0, 0, 1)])
    assert pick_to_rate(candidates, np.empty((0, 3)), limit=2) == [0, 1]


def test_movies_like_the_answered_ones_are_skipped_for_less_popular_different_ones():
    answered = np.stack([unit(1, 0, 0)])
    # The most popular candidate is nearly the movie already answered.
    candidates = np.stack([unit(1, 0.05, 0), unit(0, 1, 0), unit(0, 0, 1)])
    assert pick_to_rate(candidates, answered, limit=1) == [1]


def test_each_pick_counts_as_answered_for_the_next_one():
    # The second candidate is a near copy of the first, so the third comes before it.
    candidates = np.stack([unit(1, 0, 0), unit(1, 0.05, 0), unit(0, 1, 0)])
    assert pick_to_rate(candidates, np.empty((0, 3)), limit=2) == [0, 2]


def test_asks_for_no_more_than_there_are():
    candidates = np.stack([unit(1, 0)])
    assert pick_to_rate(candidates, np.empty((0, 2)), limit=5) == [0]
    assert pick_to_rate(np.empty((0, 2)), np.empty((0, 2)), limit=5) == []


# Match % as a predicted rating


def test_a_movie_is_predicted_from_the_ratings_of_the_movies_most_like_it():
    # Rows: movies to predict. Columns: rated movies (5, 1 and 3 stars).
    similarity = np.array([[0.9, 0.0, 0.0], [0.0, 0.8, 0.0], [0.5, 0.5, 0.0]])
    predicted = predicted_stars(similarity, np.array([5, 1, 3]))
    assert predicted[0] > 4.2  # Like the 5-star movie.
    assert predicted[1] < 1.9  # Like the 1-star movie.
    assert predicted[2] == pytest.approx(3.0)  # Halfway.


def test_unlike_movies_say_nothing_so_the_users_average_is_predicted():
    similarity = np.array([[0.0, -0.4, 0.0]])
    assert predicted_stars(similarity, np.array([5, 4, 3]))[0] == pytest.approx(4.0)


def test_weak_likeness_is_pulled_towards_the_users_average():
    stars = np.array([5, 1])
    strong = predicted_stars(np.array([[0.9, 0.0]]), stars)[0]
    weak = predicted_stars(np.array([[0.1, 0.0]]), stars)[0]
    assert 3.0 < weak < strong < 5.0


def test_only_the_nearest_neighbours_count():
    # 25 rated movies a little alike at 1 star, 20 very alike at 5 stars.
    similarity = np.array([[0.2] * 25 + [0.9] * 20])
    stars = np.array([1] * 25 + [5] * 20)
    assert predicted_stars(similarity, stars)[0] > 4.5


def test_match_percentage_scales_predicted_stars_from_1_to_99():
    assert predicted_percentages(np.array([5.0, 3.0, 1.0, 4.0])).tolist() == [99, 50, 1, 75]


def test_ranks_put_the_best_prediction_first_then_the_most_similar():
    predicted = np.array([4.0, 4.5, 4.0, 3.0])
    similarity = np.array([0.1, 0.0, 0.3, 0.9])
    assert predicted_ranks(predicted, similarity).tolist() == [3, 1, 2, 4]


def test_equal_predictions_and_similarities_keep_their_order():
    assert predicted_ranks(np.array([4.0, 4.0]), np.array([0.2, 0.2])).tolist() == [1, 2]


# The "similarity" method: rank in the catalog.


def test_match_percentage_is_the_rank_in_the_catalog_from_1_to_99():
    similarities = np.array([0.1, 0.9, -0.5, 0.4, 0.2])
    assert similarity_percentages(similarities).tolist() == [26, 99, 1, 75, 50]


def test_a_catalog_of_one_movie_is_a_full_match():
    assert similarity_percentages(np.array([0.3])).tolist() == [99]


def test_ranks_put_the_most_similar_first():
    assert similarity_ranks(np.array([0.1, 0.9, -0.5, 0.4])).tolist() == [3, 1, 4, 2]


def test_equal_similarities_get_ranks_and_percentages_in_the_same_order():
    similarities = np.array([0.5, 0.2, 0.5, 0.5, 0.2])
    ranks = similarity_ranks(similarities)
    percentages = similarity_percentages(similarities)
    by_rank = [int(percentages[i]) for i in np.argsort(ranks)]
    assert by_rank == sorted(by_rank, reverse=True)
