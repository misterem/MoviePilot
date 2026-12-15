import pytest

from catalog.language_codes import code_for


@pytest.mark.parametrize(
    ("name", "code"),
    [
        ("French", "fr"),
        ("English", "en"),
        ("Korean", "ko"),
        ("Japanese", "ja"),
        ("Mandarin", "zh"),
        ("Cantonese", "cn"),
        ("Persian", "fa"),
        ("Dutch", "nl"),
        ("Flemish", "nl"),
        ("Catalan", "ca"),
        ("Khmer", "km"),
        ("Scottish Gaelic", "gd"),
        ("Irish Gaelic", "ga"),
        ("Haitian Creole", "ht"),
        ("Greenlandic", "kl"),
        ("Kirghiz", "ky"),
        ("Klingon", None),
        ("No Language", None),
    ],
)
def test_imdb_language_names_become_the_codes_tmdb_uses(name, code):
    assert code_for(name) == code
