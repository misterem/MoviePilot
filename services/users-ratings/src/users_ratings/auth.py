"""Google sign-in, our session cookie, and who is signed in."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi.security import APIKeyCookie
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from moviepilot_common import ProblemError

from . import sessions
from .google import GoogleUnavailable, InvalidGoogleToken
from .models import User

MAX_ID = 2**31 - 1
router = APIRouter(tags=["accounts"])


def get_session(request: Request):
    with Session(request.app.state.engine) as session:
        yield session


SessionDep = Annotated[Session, Depends(get_session)]
# Documents the cookie in the contract. Missing or wrong is our own 401 problem below.
session_cookie = APIKeyCookie(name=sessions.COOKIE, auto_error=False)


def current_user(
    request: Request,
    session: SessionDep,
    token: Annotated[str | None, Depends(session_cookie)],
) -> User:
    user_id = sessions.read(token, request.app.state.settings.jwt_secret) if token else None
    user = session.get(User, user_id) if user_id is not None and user_id <= MAX_ID else None
    if user is None:
        raise ProblemError(401, "not_signed_in", "Sign in first")
    return user


UserDep = Annotated[User, Depends(current_user)]


class AuthConfig(BaseModel):
    google_client_id: str | None


class SignIn(BaseModel):
    credential: str = Field(min_length=1, max_length=4096, description="Google's ID token")


class Me(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    email: str


@router.get("/auth/config")
def auth_config(request: Request) -> AuthConfig:
    """What the sign-in button needs. No client id means sign-in is turned off."""
    return AuthConfig(google_client_id=request.app.state.settings.google_client_id or None)


@router.post("/auth/google")
def sign_in(body: SignIn, request: Request, response: Response, session: SessionDep) -> Me:
    """Checks Google's ID token, creates the account the first time, and sets our cookie."""
    settings = request.app.state.settings
    if not settings.google_client_id:
        raise ProblemError(503, "sign_in_not_configured", "Google sign-in is not set up")
    try:
        account = request.app.state.google.verify(body.credential)
    except InvalidGoogleToken:
        raise ProblemError(
            401, "invalid_google_token", "Google did not confirm this sign-in"
        ) from None
    except GoogleUnavailable:
        raise ProblemError(503, "google_unavailable", "Google sign-in is unavailable") from None
    upsert = insert(User).values(google_sub=account.sub, email=account.email, name=account.name)
    user = session.scalars(
        upsert.on_conflict_do_update(
            index_elements=[User.google_sub],
            set_={"email": upsert.excluded.email, "name": upsert.excluded.name},
        ).returning(User)
    ).one()
    me = Me.model_validate(user)
    session.commit()
    token = sessions.issue(me.id, settings.jwt_secret)
    sessions.set_cookie(response, token, secure=settings.cookie_secure)
    return me


@router.post("/auth/sign-out", status_code=204)
def sign_out(request: Request, response: Response) -> None:
    sessions.delete_cookie(response, secure=request.app.state.settings.cookie_secure)


@router.get("/me")
def me(user: UserDep) -> Me:
    return Me.model_validate(user)
