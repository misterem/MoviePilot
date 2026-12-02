"""Run it with: docker compose run --rm omdb-enricher"""

import os
import sys

from .enricher import CatalogClient, CatalogError, run
from .omdb import OmdbClient


def main() -> int:
    missing = [
        name
        for name in ("CATALOG_URL", "ENRICHER_SECRET", "OMDB_API_KEY")
        if not os.environ.get(name)
    ]
    if missing:
        print(f"Set {', '.join(missing)}", file=sys.stderr)
        return 1
    catalog = CatalogClient(os.environ["CATALOG_URL"], os.environ["ENRICHER_SECRET"])
    try:
        finished = run(catalog, OmdbClient(os.environ["OMDB_API_KEY"]))
    except CatalogError as error:
        print(f"Stopped: catalog failed ({error})", file=sys.stderr)
        return 1
    return 0 if finished else 1


if __name__ == "__main__":
    sys.exit(main())
