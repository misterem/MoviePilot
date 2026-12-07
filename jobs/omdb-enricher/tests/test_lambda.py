import boto3
import httpx2
import pytest
from moto import mock_aws

from omdb_enricher.enricher import CatalogClient
from omdb_enricher.lambda_handler import RESERVE_MARGIN_MS, Config, enrich, load_config
from omdb_enricher.omdb import OmdbClient

from .test_omdb_enricher import FakeCatalog, FakeOmdb


def start(catalog, omdb, remaining_ms=lambda: 15 * 60_000):
    return enrich(
        CatalogClient("https://site/api/catalog", "secret", httpx2.MockTransport(catalog)),
        OmdbClient("omdb-key", httpx2.MockTransport(omdb)),
        remaining_ms,
    )


def test_a_run_stores_scores_until_nothing_is_left():
    catalog = FakeCatalog(45)
    assert start(catalog, FakeOmdb()) == {"status": "done", "stored": 45}
    assert len(catalog.stored) == 45


def test_a_run_stops_reserving_before_the_lambda_time_runs_out():
    catalog = FakeCatalog(100)
    # Plenty of time for the first two batches, then too little for another.
    times = iter([10 * 60_000, 9 * 60_000, RESERVE_MARGIN_MS - 1])
    result = start(catalog, FakeOmdb(), lambda: next(times))
    assert result == {"status": "out_of_time", "stored": 40}
    # The rest stay with catalog for the next run.
    assert len(catalog.waiting) == 60


@pytest.mark.parametrize(
    "answer",
    [
        httpx2.ConnectTimeout("EC2 is stopped"),
        httpx2.ConnectError("refused"),
        httpx2.Response(502, json={}),
        httpx2.Response(503, json={}),
    ],
)
def test_an_unreachable_catalog_ends_the_run_without_an_error(answer):
    omdb = FakeOmdb()

    def catalog(request):
        if isinstance(answer, Exception):
            raise answer
        return answer

    assert start(catalog, omdb) == {"status": "catalog_unreachable", "stored": 0}
    assert omdb.calls == 0


@pytest.mark.parametrize("status", [401, 500])
def test_any_other_catalog_failure_is_an_error(status):
    from omdb_enricher.enricher import CatalogError

    with pytest.raises(CatalogError):
        start(lambda request: httpx2.Response(status, json={}), FakeOmdb())


def test_omdb_refusing_ends_the_run_as_stopped():
    omdb = FakeOmdb(everything={"Response": "False", "Error": "Request limit reached!"})
    assert start(FakeCatalog(5), omdb) == {"status": "stopped", "stored": 0}


@mock_aws
def test_config_comes_from_ssm():
    ssm = boto3.client("ssm", region_name="us-east-1")
    ssm.put_parameter(Name="/moviepilot/SITE_ADDRESS", Value="movies.example.test", Type="String")
    ssm.put_parameter(Name="/moviepilot/ENRICHER_SECRET", Value="s3cret", Type="SecureString")
    ssm.put_parameter(Name="/moviepilot/OMDB_API_KEY", Value="key", Type="SecureString")
    assert load_config(ssm, "/moviepilot/") == Config(
        catalog_url="https://movies.example.test/api/catalog",
        enricher_secret="s3cret",
        omdb_api_key="key",
    )


@mock_aws
def test_a_missing_parameter_is_named():
    ssm = boto3.client("ssm", region_name="us-east-1")
    ssm.put_parameter(Name="/moviepilot/SITE_ADDRESS", Value="movies.example.test", Type="String")
    with pytest.raises(RuntimeError, match="ENRICHER_SECRET, OMDB_API_KEY"):
        load_config(ssm, "/moviepilot/")
