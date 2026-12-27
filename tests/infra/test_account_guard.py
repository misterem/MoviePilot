"""infra/aws/common.sh: the scripts run by hand must say which account they change, because the
CLI's default profile can be another one. AWS is faked (moto). Needs the AWS CLI."""

import os
import shutil
import subprocess
import urllib.request
from pathlib import Path

import boto3
import pytest
from moto.server import ThreadedMotoServer

AWS_DIR = Path(__file__).parents[2] / "infra/aws"
KEYS = {"aws_access_key_id": "test", "aws_secret_access_key": "test"}

pytestmark = pytest.mark.skipif(shutil.which("aws") is None, reason="needs the AWS CLI")


@pytest.fixture
def env(tmp_path):
    server = ThreadedMotoServer(port=0)
    server.start()
    host, port = server.get_host_and_port()
    # Every moto server in this process shares one memory.
    reset = urllib.request.Request(f"http://{host}:{port}/moto-api/reset", method="POST")
    urllib.request.urlopen(reset)
    config = tmp_path / "config"
    config.write_text(
        "[default]\nregion = us-east-1\n"
        "[profile site]\naws_access_key_id = test\naws_secret_access_key = test\n"
    )
    yield {
        "PATH": os.environ["PATH"],
        "HOME": str(tmp_path),
        "AWS_CONFIG_FILE": str(config),
        "AWS_REGION": "us-east-1",
        "AWS_ENDPOINT_URL": f"http://{host}:{port}",
    }
    server.stop()


def stack(env, value, output="Environment"):
    client = boto3.client(
        "cloudformation", endpoint_url=env["AWS_ENDPOINT_URL"], region_name="us-east-1", **KEYS
    )
    template = (
        '{"Resources": {"T": {"Type": "AWS::SNS::Topic"}},'
        f'"Outputs": {{"{output}": {{"Value": "{value}"}}}}}}'
    )
    client.create_stack(StackName="moviepilot", TemplateBody=template)


def guard(env, answer=""):
    return subprocess.run(
        ["bash", "-c", f"set -euo pipefail; source {AWS_DIR}/common.sh; name_the_account; echo go"],
        env=env,
        input=answer,
        capture_output=True,
        text=True,
    )


def test_without_a_profile_nothing_runs(env):
    result = guard(env)
    assert result.returncode != 0
    assert "AWS_PROFILE" in result.stderr
    assert "go" not in result.stdout


@pytest.mark.parametrize("script", ["put-secrets.sh", "put-model.sh", "push-local-db.sh"])
def test_the_scripts_run_by_hand_use_the_guard(env, script):
    result = subprocess.run([AWS_DIR / script], env=env, capture_output=True, text=True)
    assert result.returncode != 0
    assert "AWS_PROFILE" in result.stderr


def test_live_asks_first(env):
    stack(env, "live")
    env["AWS_PROFILE"] = "site"
    assert guard(env, "no\n").returncode != 0
    assert guard(env, "").returncode != 0
    result = guard(env, "live\n")
    assert result.stdout.endswith("go\n")
    assert "site" in result.stderr and "123456789012" in result.stderr
    assert guard({**env, "CONFIRM": "live"}).returncode == 0


def test_the_lab_is_named_but_not_asked_about(env):
    stack(env, "lab")
    result = guard({**env, "AWS_PROFILE": "site"})
    assert result.returncode == 0
    assert "lab" in result.stderr


def test_a_stack_that_does_not_say_which_it_is_is_refused(env):
    """The course's site from before the move: "live" must not get past this."""
    stack(env, "a-bucket", output="BucketName")
    result = guard({**env, "AWS_PROFILE": "site", "CONFIRM": "live"})
    assert result.returncode != 0
    assert "does not say" in result.stderr


def test_an_account_without_a_stack_is_treated_like_live(env):
    env["AWS_PROFILE"] = "site"
    assert guard(env, "").returncode != 0


def test_github_actions_needs_no_profile(env):
    """The deploy workflow signs in with its role."""
    env |= {"GITHUB_ACTIONS": "true", "AWS_ACCESS_KEY_ID": "test", "AWS_SECRET_ACCESS_KEY": "test"}
    assert guard(env).returncode == 0
