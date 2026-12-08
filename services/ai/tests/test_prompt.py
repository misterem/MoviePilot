from ai.llm import Generation, cost
from ai.prompt import grounding_key, user_message

MOVIE = {
    "title": "Ex Machina",
    "year": 2015,
    "genres": ["Drama", "Science Fiction"],
    "director": "Alex Garland",
    "cast": ["A", "B", "C", "D", "E", "F"],
    "overview": "A programmer tests a robot.",
}
ARRIVAL = {
    "title": "Arrival",
    "year": 2016,
    "genres": ["Science Fiction"],
    "director": "Denis V",
    "overview": "A linguist meets silent ships.",
}
RATED = [(ARRIVAL, 5), ({"title": "Saw", "year": 2004}, 1)]


def test_the_message_gives_the_first_five_cast_members_only():
    text = user_message(MOVIE, RATED)
    assert "A, B, C, D, E" in text
    assert "F" not in text.split("Starring:")[1].split("\n")[0]


def test_rated_movies_come_with_their_stars_genres_director_and_overview():
    text = user_message(MOVIE, RATED)
    assert (
        "- Arrival (2016): 5 stars. Genres: Science Fiction. Directed by Denis V."
        " Overview: A linguist meets silent ships."
    ) in text
    assert "- Saw (2004): 1 star.\n" in text


def test_missing_facts_are_left_out_rather_than_written_as_none():
    text = user_message(MOVIE | {"director": None, "overview": None, "year": None}, RATED)
    assert "None" not in text


def test_the_key_changes_with_the_grounding_and_the_model_only():
    key = grounding_key("model-a", user_message(MOVIE, RATED))
    assert key == grounding_key("model-a", user_message(MOVIE, RATED))
    assert key != grounding_key("model-b", user_message(MOVIE, RATED))
    assert key != grounding_key("model-a", user_message(MOVIE, [(ARRIVAL, 4)]))


def test_cost_is_known_for_the_models_we_use_and_none_otherwise():
    generation = Generation("x", "anthropic.claude-haiku-4-5", 1_000_000, 100_000)
    assert cost(generation) == {"input": 1.0, "output": 0.5, "total": 1.5}
    assert cost(Generation("x", "other", 1, 1)) is None
