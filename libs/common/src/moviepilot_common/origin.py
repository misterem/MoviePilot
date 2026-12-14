"""Only our CloudFront distribution may use the services' ports.

In production the instance's security group lets in only CloudFront, but any CloudFront
distribution, someone else's too, could point at the instance. Ours adds a secret header
(`X-Origin-Verify`, the value of ORIGIN_SECRET); a request that came through CloudFront (it always
carries `X-Amz-Cf-Id`) without it is refused. Calls between services on the Docker network and
health checks do not come through CloudFront, so they need nothing. Without ORIGIN_SECRET (locally,
tests) nothing is checked.
"""

import hmac
import os

from starlette.types import ASGIApp, Receive, Scope, Send

from .errors import problem_response

CLOUDFRONT_HEADER = b"x-amz-cf-id"
SECRET_HEADER = b"x-origin-verify"


class OriginCheck:
    def __init__(self, app: ASGIApp, secret: str):
        self.app = app
        self.secret = secret.encode()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            headers = dict(scope["headers"])
            if CLOUDFRONT_HEADER in headers and not hmac.compare_digest(
                headers.get(SECRET_HEADER, b""), self.secret
            ):
                response = problem_response(
                    403, "forbidden_origin", "Requests must come through the site"
                )
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


def origin_secret() -> str:
    return os.environ.get("ORIGIN_SECRET", "")
