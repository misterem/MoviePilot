"""Turns `aws ssm get-parameters-by-path --output json` (stdin) into a compose .env file (stdout).

Usage: render_env.py <prefix> [NAME=value ...]   (extra, non-secret lines appended as given)
Values are written in single quotes, which compose reads literally (no $ interpolation).
"""

import json
import re
import sys

NAME = re.compile(r"^[A-Z][A-Z0-9_]*$")


def render(parameters: list[dict], prefix: str, extra: list[str]) -> str:
    lines = []
    for parameter in sorted(parameters, key=lambda p: p["Name"]):
        name = parameter["Name"].removeprefix(prefix)
        value = parameter["Value"]
        if not NAME.match(name):
            raise ValueError(f"{parameter['Name']}: not a valid variable name")
        if "'" in value or "\n" in value:
            raise ValueError(f"{parameter['Name']}: quotes and newlines are not supported")
        lines.append(f"{name}='{value}'")
    lines.extend(extra)
    return "\n".join(lines) + "\n"


def main() -> int:
    prefix, extra = sys.argv[1], sys.argv[2:]
    try:
        sys.stdout.write(render(json.load(sys.stdin)["Parameters"], prefix, extra))
    except ValueError as error:
        print(f"render_env: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
