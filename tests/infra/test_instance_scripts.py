"""What runs by itself on the instance besides boot, deploy and restore: the Bedrock credentials and
the health check. AWS is faked (moto). Needs the AWS CLI."""

import json
import os
import shutil
import subprocess
import threading
import time
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import boto3
import botocore.exceptions
import botocore.session
import pytest
from moto.server import ThreadedMotoServer

SCRIPTS = Path(__file__).parents[2] / "infra/aws/ec2"
ROLE = "arn:aws:iam::123456789012:role/moviepilot-bedrock"
KEYS = {"aws_access_key_id": "test", "aws_secret_access_key": "test"}

pytestmark = pytest.mark.skipif(shutil.which("aws") is None, reason="needs the AWS CLI")


@pytest.fixture(scope="module")
def aws_url():
    server = ThreadedMotoServer(port=0)
    server.start()
    host, port = server.get_host_and_port()
    yield f"http://{host}:{port}"
    server.stop()


@pytest.fixture
def env(tmp_path, aws_url):
    return {
        "PATH": os.environ["PATH"],
        "HOME": str(tmp_path),
        "MOVIEPILOT_CONFIG": "/nonexistent",
        "BUCKET": "unused",
        "AWS_REGION": "us-east-1",
        "AWS_ENDPOINT_URL": aws_url,
        "AWS_ACCESS_KEY_ID": "test",
        "AWS_SECRET_ACCESS_KEY": "test",
        "AWS_MAX_ATTEMPTS": "1",
        "DATA_DIR": str(tmp_path),
        "BEDROCK_DIR": str(tmp_path / "run/bedrock"),
        "BEDROCK_ROLE_ARN": ROLE,
    }


def run(name, env):
    return subprocess.run(["bash", SCRIPTS / name], env=env, capture_output=True, text=True)


# ---------- Bedrock credentials ----------


def container_session(env, monkeypatch):
    """botocore as in the ai container: the credentials' folder is mounted at /aws, and the config
    from the data disk at /etc/aws."""
    config = Path(env["HOME"]) / "config-seen-by-the-container"
    text = (Path(env["DATA_DIR"]) / "bedrock/config").read_text()
    config.write_text(text.replace("/aws/", f"{env['BEDROCK_DIR']}/"))
    for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_PROFILE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AWS_CONFIG_FILE", str(config))
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", "/nonexistent")
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")
    return botocore.session.Session()


def test_the_containers_get_the_roles_credentials_and_pick_up_new_ones(env, monkeypatch):
    folder = Path(env["BEDROCK_DIR"])
    assert run("bedrock-credentials.sh", env).returncode == 0
    credentials = container_session(env, monkeypatch).get_credentials()
    first = credentials.get_frozen_credentials()
    assert first.token
    lasts = json.loads((folder / "credentials.json").read_text())["Expiration"]
    assert datetime.fromisoformat(lasts) > datetime.now(UTC) + timedelta(minutes=50)

    # Nearly expired: the SDK reads the file again and finds what the timer wrote meanwhile.
    assert run("bedrock-credentials.sh", env).returncode == 0
    credentials._expiry_time = datetime.now(UTC) + timedelta(minutes=1)
    assert credentials.get_frozen_credentials().access_key != first.access_key


def test_after_a_restart_a_call_before_the_credentials_are_there_is_not_remembered(
    env, monkeypatch
):
    """Docker starts ai before boot.sh runs. The RAM disk is empty then; the data disk is not."""
    assert run("bedrock-credentials.sh", env).returncode == 0
    shutil.rmtree(Path(env["BEDROCK_DIR"]).parent)
    session = container_session(env, monkeypatch)
    with pytest.raises(botocore.exceptions.CredentialRetrievalError):
        session.get_credentials()

    assert run("bedrock-credentials.sh", env).returncode == 0
    assert session.get_credentials().get_frozen_credentials().token


def test_only_root_and_the_containers_can_read_them(env):
    folder = Path(env["BEDROCK_DIR"])
    folder.parent.mkdir(mode=0o755)  # As Docker makes it, if a container starts first.
    assert run("bedrock-credentials.sh", env).returncode == 0
    assert folder.parent.stat().st_mode & 0o777 == 0o700
    # Read by the container's own user, through the mount.
    assert (folder / "credentials.json").stat().st_mode & 0o777 == 0o644


def test_a_failure_keeps_the_credentials_there_are(env):
    file = Path(env["BEDROCK_DIR"]) / "credentials.json"
    assert run("bedrock-credentials.sh", env).returncode == 0
    before = file.read_text()
    result = run("bedrock-credentials.sh", {**env, "AWS_ENDPOINT_URL": "http://127.0.0.1:9"})
    assert result.returncode != 0
    assert file.read_text() == before
    assert json.loads(before)["SecretAccessKey"] not in result.stdout + result.stderr


def test_without_a_role_nothing_is_written(env):
    """The lab: its Bedrock API key comes from SSM. A config there would make boto3 look for the
    credentials all the same, and fail."""
    assert run("bedrock-credentials.sh", {**env, "BEDROCK_ROLE_ARN": ""}).returncode == 0
    assert not Path(env["BEDROCK_DIR"]).exists()
    assert not (Path(env["DATA_DIR"]) / "bedrock").exists()


# ---------- Health ----------


@pytest.fixture
def service():
    """Stands in for the services: answers /health with `status`."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(self.server.status)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    server.status = 200
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()


def metrics(aws_url) -> dict[str, float]:
    client = boto3.client("cloudwatch", endpoint_url=aws_url, region_name="us-east-1", **KEYS)
    now = datetime.now(UTC)
    found = {}
    for name in ("Healthy", "DiskUsedPercent"):
        points = client.get_metric_statistics(
            Namespace="MoviePilot",
            MetricName=name,
            StartTime=now - timedelta(hours=1),
            EndTime=now + timedelta(minutes=1),
            Period=7200,
            Statistics=["Minimum"],
        )["Datapoints"]
        if points:
            found[name] = min(p["Minimum"] for p in points)
    return found


def test_health_is_reported_only_live_and_a_service_down_is_unhealthy(env, service, aws_url):
    env |= {"HEALTH_PORTS": str(service.server_port)}
    assert run("health.sh", {**env, "ENVIRONMENT": "lab"}).returncode == 0
    assert metrics(aws_url) == {}

    env["ENVIRONMENT"] = "live"
    assert run("bedrock-credentials.sh", env).returncode == 0
    assert run("health.sh", env).returncode == 0
    reported = metrics(aws_url)
    assert reported["Healthy"] == 1
    assert 0 < reported["DiskUsedPercent"] <= 100

    service.status = 500
    result = run("health.sh", env)
    assert f"port {service.server_port}" in result.stderr
    assert metrics(aws_url)["Healthy"] == 0


def test_credentials_that_are_not_renewed_are_unhealthy(env, service):
    env |= {"HEALTH_PORTS": str(service.server_port), "ENVIRONMENT": "live"}
    assert run("bedrock-credentials.sh", env).returncode == 0
    assert "Unhealthy" not in run("health.sh", env).stderr
    old = time.time() - 50 * 60
    os.utime(Path(env["BEDROCK_DIR"]) / "credentials.json", (old, old))
    assert "Bedrock credentials" in run("health.sh", env).stderr
