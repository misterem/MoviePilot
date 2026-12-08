import pytest

from ai.prompt import (
    CAST_SHOWN,
    PROMPT_VERSION,
    SYSTEM,
    as_lines,
    grounding_key,
    prompt_facts,
    user_message,
)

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


def test_the_traced_facts_are_those_the_prompt_uses():
    movie = {
        "title": "Ex Machina",
        "year": 2015,
        "genres": ["Drama"],
        "director": None,
        "cast": [f"Actor {i}" for i in range(9)],
        "overview": "A programmer tests a robot.",
        "runtime": 108,
        "poster_url": "https://example.org/p.jpg",
    }
    facts = prompt_facts(movie)
    assert set(facts) == {"title", "year", "genres", "cast", "overview"}
    assert len(facts["cast"]) == CAST_SHOWN
    assert "cast" not in prompt_facts(movie, cast=False)


def test_each_sentence_is_asked_for_in_its_own_tag():
    # The page shows each line as a bullet. Version 5 makes the one-line answers again.
    assert "<point>" in SYSTEM
    assert PROMPT_VERSION == 5


def test_the_points_become_one_line_each():
    answer = "<point>You gave Moon 5 stars.</point>\n<point> It is just as quiet. </point>"
    assert as_lines(answer) == "You gave Moon 5 stars.\nIt is just as quiet."


def test_an_answer_without_tags_is_kept_as_it_is():
    assert as_lines("You gave Moon 5 stars. It is quiet.") == "You gave Moon 5 stars. It is quiet."


@pytest.mark.parametrize(
    ("answer", "lines"),
    [
        ("<point>A.</point><point>B.", "A.\nB."),  # The last tag is never closed.
        ("<point>A. <point>B.", "A.\nB."),  # No closing tags at all.
        ("<point><point>A.</point></point>", "A."),  # Nested.
        ("<point>A\n  still A.</point>\n<point>B.</point>", "A still A.\nB."),
        ("A.\n B. ", "A.\nB."),  # No tags: each line as it is.
    ],
)
def test_odd_answers_still_give_one_clean_line_per_point(answer, lines):
    assert as_lines(answer) == lines


def test_an_answer_of_empty_tags_gives_no_text():
    assert as_lines("<point> </point>\n<point></point>") == ""
