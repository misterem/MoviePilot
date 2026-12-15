"""Fills in the original and spoken languages of stored movies that miss either, from TMDB.

Production needs it once after each column was added; it needs no MovieLens file, unlike the
seed. Safe to run again. Run it with: python -m catalog.languages
"""

import os
import sys
from datetime import UTC, datetime

from moviepilot_common import Settings, make_engine

from .seed import fill_languages
from .tmdb import TmdbClient, TmdbError


def main() -> int:
    api_key = os.environ.get("TMDB_API_KEY")
    if not api_key:
        print("Set TMDB_API_KEY", file=sys.stderr)
        return 1
    try:
        fill_languages(make_engine(Settings().database_url), TmdbClient(api_key), datetime.now(UTC))
    except TmdbError as error:
        print(f"Stopped: {error}. Run it again to continue.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
