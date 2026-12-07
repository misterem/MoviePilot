import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "render_env", Path(__file__).parents[2] / "infra/aws/ec2/render_env.py"
)
render_env = importlib.util.module_from_spec(spec)
spec.loader.exec_module(render_env)


def parameter(name, value):
    return {"Name": f"/moviepilot/{name}", "Value": value}


def test_parameters_become_literal_env_lines_with_the_extra_ones_last():
    text = render_env.render(
        [parameter("JWT_SECRET", "a$b{c}"), parameter("CATALOG_DB_PASSWORD", "abc123")],
        "/moviepilot/",
        ["IMAGE_PREFIX=registry/moviepilot"],
    )
    assert text == (
        "CATALOG_DB_PASSWORD='abc123'\nJWT_SECRET='a$b{c}'\nIMAGE_PREFIX=registry/moviepilot\n"
    )


@pytest.mark.parametrize(
    ("name", "value", "message"),
    [
        ("JWT_SECRET", "it's", "quotes"),
        ("JWT_SECRET", "two\nlines", "newlines"),
        ("lower-case", "x", "variable name"),
    ],
)
def test_a_value_compose_could_misread_is_refused_by_name(name, value, message):
    with pytest.raises(ValueError, match=message) as error:
        render_env.render([parameter(name, value)], "/moviepilot/", [])
    assert f"/moviepilot/{name}" in str(error.value)
