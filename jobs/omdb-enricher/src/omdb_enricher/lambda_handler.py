"""The OMDB job as an AWS Lambda, started every hour by EventBridge Scheduler.

It calls catalog through the public site (Caddy, HTTPS). While EC2 is stopped catalog cannot be
reached: the run ends quietly and a later one catches up. Catalog counts the OMDB calls per UTC
day, so hourly runs never go over the daily limit.
"""

import os
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache
from typing import Any

from .enricher import CatalogClient, CatalogError
from .enricher import enrich as enrich_movies
from .omdb import OmdbClient

# The slowest possible batch: 20 movies x (OMDB 10 s + catalog 10 s) = 400 s. Stop reserving when
# less than that (plus a margin) is left of the 15-minute limit, so a run never ends with movies
# reserved but not fetched.
RESERVE_MARGIN_MS = 450_000
PARAMETERS = ("SITE_ADDRESS", "ENRICHER_SECRET", "OMDB_API_KEY")


@dataclass(frozen=True)
class Config:
    catalog_url: str
    enricher_secret: str
    omdb_api_key: str


def load_config(ssm: Any, prefix: str) -> Config:
    names = [prefix + name for name in PARAMETERS]
    answer = ssm.get_parameters(Names=names, WithDecryption=True)
    values = {p["Name"].removeprefix(prefix): p["Value"] for p in answer["Parameters"]}
    if missing := [name for name in PARAMETERS if not values.get(name)]:
        raise RuntimeError(f"Missing SSM parameters under {prefix}: {', '.join(missing)}")
    return Config(
        catalog_url=f"https://{values['SITE_ADDRESS']}/api/catalog",
        enricher_secret=values["ENRICHER_SECRET"],
        omdb_api_key=values["OMDB_API_KEY"],
    )


def enrich(
    catalog: CatalogClient, omdb: OmdbClient, remaining_ms: Callable[[], int]
) -> dict[str, Any]:
    try:
        outcome = enrich_movies(
            catalog, omdb, keep_going=lambda: remaining_ms() > RESERVE_MARGIN_MS
        )
    except CatalogError as error:
        if not error.unreachable:
            raise
        print(f"Catalog unreachable ({error}); the site is probably stopped. Next run continues")
        return {"status": "catalog_unreachable", "stored": error.stored}
    return {"status": outcome.status, "stored": outcome.stored}


@cache
def _config() -> Config:
    import boto3  # in the Lambda runtime; not needed by the compose job

    return load_config(boto3.client("ssm"), os.environ.get("PARAMETER_PREFIX", "/moviepilot/"))


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    config = _config()
    return enrich(
        CatalogClient(config.catalog_url, config.enricher_secret),
        OmdbClient(config.omdb_api_key),
        context.get_remaining_time_in_millis,
    )
