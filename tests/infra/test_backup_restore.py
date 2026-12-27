"""The EC2 backup and restore scripts against a real Postgres (set up like compose's) and a fake S3
(moto). Needs Docker and the AWS CLI."""

import os
import re
import shutil
import subprocess
from pathlib import Path

import boto3
import pytest
from moto.server import ThreadedMotoServer
from testcontainers.community.postgres import PostgresContainer

ROOT = Path(__file__).parents[2]
SCRIPTS = ROOT / "infra/aws/ec2"
BUCKET = "moviepilot-test"

pytestmark = pytest.mark.skipif(shutil.which("aws") is None, reason="needs the AWS CLI")


@pytest.fixture(scope="module")
def s3_url():
    server = ThreadedMotoServer(port=0)
    server.start()
    host, port = server.get_host_and_port()
    yield f"http://{host}:{port}"
    server.stop()


@pytest.fixture(scope="module")
def database():
    container = (
        PostgresContainer(
            "pgvector/pgvector:1.0.0-pg18-trixie",
            username="postgres",
            dbname="moviepilot",
            password="test",
        )
        .with_volume_mapping(
            str(ROOT / "infra/postgres/init.sh"), "/docker-entrypoint-initdb.d/init.sh", "ro"
        )
        .with_env("USERS_RATINGS_DB_PASSWORD", "test")
        .with_env("CATALOG_DB_PASSWORD", "test")
        .with_env("RECOMMENDER_DB_PASSWORD", "test")
        .with_env("AI_DB_PASSWORD", "test")
    )
    with container:
        yield container


@pytest.fixture
def env(s3_url, database, tmp_path):
    s3 = boto3.client(
        "s3",
        endpoint_url=s3_url,
        region_name="us-east-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )
    s3.create_bucket(Bucket=BUCKET)
    yield {
        "PATH": os.environ["PATH"],
        "HOME": str(tmp_path),
        "MOVIEPILOT_CONFIG": "/nonexistent",
        "BUCKET": BUCKET,
        "AWS_REGION": "us-east-1",
        "AWS_ENDPOINT_URL": s3_url,
        "AWS_ACCESS_KEY_ID": "test",
        "AWS_SECRET_ACCESS_KEY": "test",
        "PG_CONTAINER": database.get_wrapped_container().name,
        "DATA_DIR": str(tmp_path),
        "APP_SERVICES": "",
    }
    for item in s3.list_objects_v2(Bucket=BUCKET).get("Contents", []):
        s3.delete_object(Bucket=BUCKET, Key=item["Key"])


def script(name, env, *args, check=True):
    result = subprocess.run([SCRIPTS / name, *args], env=env, capture_output=True, text=True)
    if check and result.returncode:
        pytest.fail(f"{name} failed:\n{result.stderr}")
    return result


def sql(env, user, query):
    return subprocess.run(
        [
            "docker",
            "exec",
            "-i",
            env["PG_CONTAINER"],
            "psql",
            "-U",
            user,
            "-d",
            "moviepilot",
            "-v",
            "ON_ERROR_STOP=1",
            "-Atc",
            query,
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def backups(env, prefix="backups/"):
    s3 = boto3.client(
        "s3",
        endpoint_url=env["AWS_ENDPOINT_URL"],
        region_name="us-east-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )
    listed = s3.list_objects_v2(Bucket=BUCKET, Prefix=prefix).get("Contents", [])
    return sorted(o["Key"] for o in listed)


def test_a_backup_brings_back_tables_rows_vectors_and_permissions(env):
    sql(
        env,
        "catalog",
        "DROP TABLE IF EXISTS movies; "
        "CREATE TABLE movies (tmdb_id int PRIMARY KEY, title text, embedding vector(2)); "
        "INSERT INTO movies VALUES (1, 'Arrival', '[1,2]'), (2, 'Heat', '[3,4]')",
    )

    key = script("backup.sh", env, "test").stdout.strip()
    assert key.startswith("backups/") and key.endswith("-test.dump")
    assert backups(env) == [key]

    sql(env, "catalog", "DELETE FROM movies; INSERT INTO movies VALUES (3, 'Later', '[0,0]')")
    script("restore.sh", env)

    # Owned by the service's role again, so the service can still read and write it.
    assert sql(env, "catalog", "SELECT string_agg(title, ',' ORDER BY tmdb_id) FROM movies") == (
        "Arrival,Heat"
    )
    assert sql(env, "catalog", "SELECT embedding FROM movies WHERE tmdb_id = 1") == "[1,2]"
    assert sql(env, "postgres", "SELECT tableowner FROM pg_tables WHERE tablename = 'movies'") == (
        "catalog"
    )
    # Other services' roles still cannot read it.
    with pytest.raises(subprocess.CalledProcessError):
        sql(env, "recommender", "SELECT * FROM catalog.movies")


def test_the_first_backup_of_a_month_is_kept_as_the_months(env):
    sql(env, "catalog", "DROP TABLE IF EXISTS movies; CREATE TABLE movies (tmdb_id int)")
    sql(env, "catalog", "INSERT INTO movies VALUES (1)")
    script("backup.sh", env, "a")
    (month,) = backups(env, "monthly/")
    assert re.fullmatch(r"monthly/\d{4}-\d{2}\.dump", month)

    sql(env, "catalog", "INSERT INTO movies VALUES (2)")
    script("backup.sh", env, "b")
    assert backups(env, "monthly/") == [month]
    script("restore.sh", env, month)
    assert sql(env, "catalog", "SELECT count(*) FROM movies") == "1"


def test_a_backup_from_before_a_new_table_can_be_restored(env):
    """An older backup over a newer schema: the switch to a new account, or going back a release."""
    sql(env, "catalog", "DROP TABLE IF EXISTS movies; CREATE TABLE movies (tmdb_id int)")
    sql(env, "catalog", "INSERT INTO movies VALUES (1)")
    script("backup.sh", env, "old")
    sql(env, "ai", "CREATE TABLE added_later (id int)")

    script("restore.sh", env)
    assert sql(env, "catalog", "SELECT count(*) FROM movies") == "1"
    assert sql(env, "postgres", "SELECT to_regclass('ai.added_later') IS NULL") == "t"
    # The service still owns its schema, so its migration can add the table again.
    sql(env, "ai", "CREATE TABLE added_later (id int); DROP TABLE added_later")
    # Nothing is left on the disk: a backup holds emails.
    assert list(Path(env["DATA_DIR"], "tmp").iterdir()) == []


def test_a_restore_that_fails_leaves_the_data_as_it_was(env):
    sql(env, "catalog", "DROP TABLE IF EXISTS movies; CREATE TABLE movies (tmdb_id int)")
    sql(env, "catalog", "INSERT INTO movies VALUES (1)")
    # Its role is gone at restore time, so the restore breaks after the schemas were dropped.
    sql(
        env,
        "postgres",
        "CREATE ROLE gone; CREATE TABLE ai.t (id int); ALTER TABLE ai.t OWNER TO gone",
    )
    script("backup.sh", env, "a")
    sql(env, "postgres", "DROP TABLE ai.t; DROP ROLE gone; INSERT INTO catalog.movies VALUES (2)")

    assert script("restore.sh", env, check=False).returncode != 0
    assert sql(env, "catalog", "SELECT count(*) FROM movies") == "2"


def test_the_check_restores_into_a_scratch_database_and_leaves_the_live_one(env):
    sql(
        env,
        "catalog",
        "DROP TABLE IF EXISTS movies; CREATE TABLE movies (tmdb_id int); "
        "INSERT INTO movies VALUES (1), (2)",
    )
    script("backup.sh", env, "test")

    result = script("restore.sh", env, "--check")
    assert "catalog.movies 2" in result.stdout
    assert "Check passed" in result.stderr
    assert (
        sql(env, "postgres", "SELECT count(*) FROM pg_database WHERE datname = 'restore_check'")
        == "0"
    )


def test_the_newest_backup_is_restored_unless_one_is_named(env):
    sql(env, "catalog", "DROP TABLE IF EXISTS movies; CREATE TABLE movies (tmdb_id int)")
    sql(env, "catalog", "INSERT INTO movies VALUES (1)")
    first = script("backup.sh", env, "a").stdout.strip()
    sql(env, "catalog", "INSERT INTO movies VALUES (2)")
    script("backup.sh", env, "z")  # keys start with the UTC time; equal seconds sort by reason

    script("restore.sh", env)
    assert sql(env, "catalog", "SELECT count(*) FROM movies") == "2"
    script("restore.sh", env, first)
    assert sql(env, "catalog", "SELECT count(*) FROM movies") == "1"


def test_a_failed_dump_uploads_nothing(env):
    broken = {**env, "PG_CONTAINER": "no-such-container"}
    result = script("backup.sh", broken, "test", check=False)
    assert result.returncode != 0
    assert backups(env) == []


def test_restore_without_any_backup_fails_and_says_so(env):
    result = script("restore.sh", env, check=False)
    assert result.returncode != 0
    assert "No backup" in result.stderr


def test_boot_sees_a_database_without_movies_as_empty(env):
    def empty():
        return subprocess.run(
            [
                "bash",
                "-c",
                f'source {SCRIPTS}/lib.sh && pg psql -U postgres -d moviepilot -Atc "$EMPTY_DB"',
            ],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()

    sql(env, "catalog", "DROP TABLE IF EXISTS movies")
    assert empty() == "t"
    sql(env, "catalog", "CREATE TABLE movies (tmdb_id int)")
    assert empty() == "t"
    sql(env, "catalog", "INSERT INTO movies VALUES (1)")
    assert empty() == "f"


def test_an_s3_error_is_not_mistaken_for_no_backup(env):
    unreachable = {**env, "AWS_ENDPOINT_URL": "http://127.0.0.1:9", "AWS_MAX_ATTEMPTS": "1"}
    result = script("restore.sh", unreachable, check=False)
    assert result.returncode != 0
    assert "No backup" not in result.stderr
    assert "Cannot list backups" in result.stderr


def test_a_database_without_movies_is_skipped_not_backed_up(env):
    sql(env, "catalog", "DROP TABLE IF EXISTS movies; CREATE TABLE movies (tmdb_id int)")
    # Not an error: a deploy to a new, empty site must still go ahead.
    result = script("backup.sh", env, "deploy")
    assert "no movies" in result.stderr
    assert result.stdout == ""
    assert backups(env) == []


def restore_if_empty(env):
    return subprocess.run(
        ["bash", "-c", f"source {SCRIPTS}/lib.sh && restore_if_empty"],
        env=env,
        capture_output=True,
        text=True,
    )


def test_an_empty_database_gets_the_newest_backup_on_boot_and_deploy(env):
    sql(
        env,
        "catalog",
        "DROP TABLE IF EXISTS movies; CREATE TABLE movies (tmdb_id int); "
        "INSERT INTO movies VALUES (1), (2)",
    )
    script("backup.sh", env, "test")
    sql(env, "catalog", "DELETE FROM movies")

    result = restore_if_empty(env)
    assert result.returncode == 0, result.stderr
    assert sql(env, "catalog", "SELECT count(*) FROM movies") == "2"

    # A database with movies is left alone.
    sql(env, "catalog", "DELETE FROM movies WHERE tmdb_id = 2")
    assert restore_if_empty(env).returncode == 0
    assert sql(env, "catalog", "SELECT count(*) FROM movies") == "1"


def test_an_empty_database_without_any_backup_starts_empty(env):
    sql(env, "catalog", "DROP TABLE IF EXISTS movies")
    result = restore_if_empty(env)
    assert result.returncode == 0, result.stderr
    assert "starting empty" in result.stderr


def test_an_empty_database_is_not_started_when_s3_cannot_be_asked(env):
    sql(env, "catalog", "DROP TABLE IF EXISTS movies")
    unreachable = {**env, "AWS_ENDPOINT_URL": "http://127.0.0.1:9", "AWS_MAX_ATTEMPTS": "1"}
    result = restore_if_empty(unreachable)
    assert result.returncode != 0
    assert "Cannot list backups" in result.stderr


def test_services_are_started_again_when_a_restore_fails(env, tmp_path):
    # A fake docker compose records what restore.sh asks of the services.
    calls = tmp_path / "calls"
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "docker").write_text(
        f'#!/bin/bash\nif [[ "$1" == compose ]]; then echo "$@" >>{calls}; exit 0; fi\n'
        f'exec {shutil.which("docker")} "$@"\n'
    )
    (fake / "docker").chmod(0o755)
    sql(
        env,
        "catalog",
        "DROP TABLE IF EXISTS movies; CREATE TABLE movies (tmdb_id int); "
        "INSERT INTO movies VALUES (1)",
    )
    script("backup.sh", env, "test")
    # The download works; pg_restore fails, because the container does not exist.
    broken = {
        **env,
        "PATH": f"{fake}:{env['PATH']}",
        "APP_SERVICES": "catalog",
        "PG_CONTAINER": "no-such-container",
    }
    result = script("restore.sh", broken, check=False)
    assert result.returncode != 0, result.stderr
    assert calls.exists(), result.stderr
    lines = calls.read_text().splitlines()
    assert " stop " in f" {lines[0]} "
    assert " up -d" in lines[-1]
