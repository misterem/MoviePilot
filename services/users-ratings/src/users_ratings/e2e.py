"""A stand-in for Google, for the end-to-end test stack only (compose.e2e.yaml sets E2E_FAKES).

It lets anyone sign in as anyone, so the service refuses to start with it and secure cookies:
the deployed site uses secure cookies, the test stack plain http on localhost."""

from .google import GoogleAccount, InvalidGoogleToken

PREFIX = "e2e:"


class E2eGoogle:
    """Accepts "e2e:<name>" and signs in as <name>@example.test."""

    def verify(self, credential: str) -> GoogleAccount:
        name = credential.removeprefix(PREFIX)
        if not credential.startswith(PREFIX) or not name.isalnum():
            raise InvalidGoogleToken("not an end-to-end test credential")
        return GoogleAccount(sub=credential, email=f"{name}@example.test", name=name.title())
