"""Loads made-up movies for the end-to-end test stack: python -m catalog.fixture <file.json>.

The file has TMDB's movie shape, so each row is built as the seed builds it; no TMDB call."""

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import Engine
from sqlalchemy.orm import Session

from moviepilot_common import Settings, make_engine

from .seed import save, to_row


def load(engine: Engine, path: Path, now: datetime) -> int:
    rows = [row for movie in json.loads(path.read_text()) if (row := to_row(movie, now))]
    with Session(engine) as session:
        save(session, rows)
    return len(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    arguments = parser.parse_args()
    engine = make_engine(Settings().database_url)
    try:
        print(f"{load(engine, arguments.file, datetime.now(UTC))} movies loaded")
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(main())
