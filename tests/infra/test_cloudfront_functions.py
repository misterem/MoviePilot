"""The CloudFront Functions in infra/aws/moviepilot.yaml (the routing Caddy did), run in Node with
CloudFront's event shape. Needs Node."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).parents[2]
TEMPLATE = ROOT / "infra/aws/moviepilot.yaml"

# Skipped only outside CI: GitHub Actions sets CI, and there a missing Node must fail.
pytestmark = pytest.mark.skipif(
    shutil.which("node") is None and not os.environ.get("CI"), reason="needs Node"
)

# Runs the function's handler on the event given as an argument and prints what it returns.
HARNESS = """
const code = require("fs").readFileSync(process.argv[2], "utf8");
const handler = new Function(code + "\\nreturn handler;")();
console.log(JSON.stringify(handler(JSON.parse(process.argv[3]))));
"""


class _Loader(yaml.SafeLoader):
    """Reads CloudFormation's short tags (!Ref, !Sub, ...) as plain values."""


_Loader.add_multi_constructor(
    "!",
    lambda loader, suffix, node: (
        loader.construct_scalar(node)
        if isinstance(node, yaml.ScalarNode)
        else loader.construct_sequence(node)
        if isinstance(node, yaml.SequenceNode)
        else loader.construct_mapping(node)
    ),
)


def function_code(name: str) -> str:
    template = yaml.load(TEMPLATE.read_text(), Loader=_Loader)
    for resource in template["Resources"].values():
        properties = resource["Properties"]
        if resource["Type"] == "AWS::CloudFront::Function" and properties["Name"] == name:
            return properties["FunctionCode"]
    raise LookupError(name)


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    folder = tmp_path_factory.mktemp("cloudfront")
    harness = folder / "harness.js"
    harness.write_text(HARNESS)

    def run(name: str, uri: str) -> dict:
        code = folder / f"{name}.js"
        code.write_text(function_code(name))
        event = {"request": {"method": "GET", "uri": uri, "querystring": {}, "headers": {}}}
        result = subprocess.run(
            ["node", str(harness), str(code), json.dumps(event)],
            capture_output=True,
            text=True,
            check=True,
        )
        return json.loads(result.stdout)

    return run


def assert_not_found(result: dict) -> None:
    assert result["statusCode"] == 404
    assert result["headers"]["content-type"]["value"] == "application/problem+json"
    body = json.loads(result["body"]["data"])
    assert body == {"type": "urn:moviepilot:problem:not_found", "title": "Not Found", "status": 404}


# ---------- moviepilot-api: /api/<service>/* ----------


@pytest.mark.parametrize(
    ("uri", "forwarded"),
    [
        ("/api/catalog/movies", "/movies"),
        ("/api/catalog/movies/603", "/movies/603"),
        ("/api/users-ratings/me", "/me"),
        ("/api/recommender/recommendations/me", "/recommendations/me"),
        ("/api/ai/ask", "/ask"),
        ("/api/ai/health", "/health"),
        ("/api/catalog/", "/"),
    ],
)
def test_service_paths_lose_their_prefix(run, uri, forwarded):
    # The services run with --root-path /api/<service>: uvicorn adds the prefix back.
    assert run("moviepilot-api", uri)["uri"] == forwarded


@pytest.mark.parametrize(
    "uri",
    [
        "/api/recommender/profiles/42/recompute",
        "/api/recommender/profiles/",
        "/api/recommender/profiles",
        # Encoded or doubled, which the service would still route to the same endpoint.
        "/api/recommender/%70rofiles/42/recompute",
        "/api/recommender//profiles/42/recompute",
    ],
)
def test_the_internal_recompute_is_not_reachable(run, uri):
    assert_not_found(run("moviepilot-api", uri))


@pytest.mark.parametrize(
    "uri",
    [
        "/api/postgres/x",
        "/api/",
        "/api/catalogue/movies",
        "/api/%zz",
        # No slash after the service: the /api/* behavior, whose origin is the UI bucket.
        "/api/catalog",
        "/api/recommender",
    ],
)
def test_unknown_api_paths_are_not_found(run, uri):
    assert_not_found(run("moviepilot-api", uri))


def test_profiles_of_other_services_are_not_blocked(run):
    assert run("moviepilot-api", "/api/catalog/profiles/1")["uri"] == "/profiles/1"


# ---------- moviepilot-ui: the React build in S3 ----------


@pytest.mark.parametrize("uri", ["/", "/movies/603", "/browse", "/rate", "/status"])
def test_app_routes_get_the_ui(run, uri):
    assert run("moviepilot-ui", uri)["uri"] == "/index.html"


@pytest.mark.parametrize("uri", ["/assets/index-abc123.js", "/favicon.svg", "/robots.txt"])
def test_files_are_served_as_they_are(run, uri):
    # A missing file is S3's error, not the UI: built files have a new name in every release.
    assert run("moviepilot-ui", uri)["uri"] == uri
