import unicodedata


def normalize(text: str) -> str:
    """Lower case without accents, so "amelie" finds "Amélie"."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))
