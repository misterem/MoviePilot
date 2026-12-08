"""infra/aws/ec2/sync-model.sh against a fake S3 (moto). Needs the AWS CLI."""

import os
import shutil
import subprocess
from pathlib import Path

import boto3
import pytest
from moto.server import ThreadedMotoServer

SCRIPT = Path(__file__).parents[2] / "infra/aws/ec2/sync-model.sh"
BUCKET = "moviepilot-test"

pytestmark = pytest.mark.skipif(shutil.which("aws") is None, reason="needs the AWS CLI")


@pytest.fixture(scope="module")
def s3_url():
    server = ThreadedMotoServer(port=0)
    server.start()
    host, port = server.get_host_and_port()
    yield f"http://{host}:{port}"
    server.stop()


@pytest.fixture
def s3(s3_url):
    client = boto3.client(
        "s3",
        endpoint_url=s3_url,
        region_name="us-east-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )
    client.create_bucket(Bucket=BUCKET)
    yield client
    for item in client.list_objects_v2(Bucket=BUCKET).get("Contents", []):
        client.delete_object(Bucket=BUCKET, Key=item["Key"])


def sync(tmp_path, endpoint):
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(tmp_path),
        "MOVIEPILOT_CONFIG": "/nonexistent",
        "BUCKET": BUCKET,
        "AWS_REGION": "us-east-1",
        "AWS_ENDPOINT_URL": endpoint,
        "AWS_ACCESS_KEY_ID": "test",
        "AWS_SECRET_ACCESS_KEY": "test",
        "AWS_MAX_ATTEMPTS": "1",
        "DATA_DIR": str(tmp_path),
    }
    result = subprocess.run([SCRIPT], env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def test_the_model_arrives_changes_and_goes(tmp_path, s3, s3_url):
    model = tmp_path / "models" / "collaborative.npz"
    assert sync(tmp_path, s3_url) == ""  # Nothing in S3: nothing to do.
    assert not model.exists()

    s3.put_object(Bucket=BUCKET, Key="models/collaborative.npz", Body=b"model 1")
    assert sync(tmp_path, s3_url) == "changed"
    assert model.read_bytes() == b"model 1"
    assert sync(tmp_path, s3_url) == ""  # The same file: no restart needed.

    # sync compares size and time to the second, and "model 2" is the same size: an upload in
    # the same second as the copy would be skipped. Real uploads are minutes apart.
    os.utime(model, (0, 0))
    s3.put_object(Bucket=BUCKET, Key="models/collaborative.npz", Body=b"model 2")
    assert sync(tmp_path, s3_url) == "changed"
    assert model.read_bytes() == b"model 2"

    s3.delete_object(Bucket=BUCKET, Key="models/collaborative.npz")
    assert sync(tmp_path, s3_url) == "changed"
    assert not model.exists()


def test_without_s3_the_file_on_disk_stays_and_the_boot_goes_on(tmp_path):
    model = tmp_path / "models" / "collaborative.npz"
    model.parent.mkdir()
    model.write_bytes(b"model 1")
    assert sync(tmp_path, "http://127.0.0.1:9") == ""  # Nothing listens on port 9.
    assert model.read_bytes() == b"model 1"
