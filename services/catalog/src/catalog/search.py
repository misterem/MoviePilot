import unicodedata

APOSTROPHES = "'’ʼ`"


def normalize(text: str) -> str:
    """Lower case words without accents or punctuation: "amelie" finds "Amélie", "oceans" finds
    "Ocean's Eleven" and "wall-e" finds "WALL·E"."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    kept = (c for c in decomposed if c not in APOSTROPHES and not unicodedata.combining(c))
    return " ".join("".join(c if c.isalnum() else " " for c in kept).split())
