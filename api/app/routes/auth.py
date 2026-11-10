"""Sign in with GitHub (OAuth web flow, through the DevAssist GitHub App).

1. /auth/login sends the browser to GitHub with a random `state`, also kept in a cookie.
2. GitHub asks the person to approve, then sends the browser to /auth/callback with a code.
3. The callback checks the state (so nobody can trick a browser into someone else's login),
   trades the code for a token, reads who the person is, and sets the session cookie.

GitHub's token is only used to read the profile and is not stored: DevAssist needs to know
who you are, not to act as you.
"""

import logging
import secrets
from typing import Annotated, TypedDict
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import RedirectResponse, Response
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select

from app.auth import (
    SESSION_COOKIE,
    Db,
    SettingsDep,
    claim_local_data,
    create_session,
    local_user,
    sign_in_enabled,
    signed_in_user,
)
from app.config import Settings
from app.models import User
from app.review.github import GITHUB_API

log = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])

GITHUB_AUTHORIZE = "https://github.com/login/oauth/authorize"
GITHUB_TOKEN = "https://github.com/login/oauth/access_token"  # noqa: S105 (a URL, not a secret)
STATE_COOKIE = "devassist_oauth_state"
STATE_MAX_AGE = 10 * 60  # seconds to finish signing in on GitHub


def get_oauth_http() -> httpx.Client:
    return httpx.Client(timeout=httpx.Timeout(30.0, connect=10.0))


OAuthHttp = Annotated[httpx.Client, Depends(get_oauth_http)]


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    login: str
    name: str | None
    avatar_url: str | None


class MeOut(BaseModel):
    sign_in_enabled: bool
    user: UserOut | None  # None when signed out; the local user when sign-in is off


class _GitHubUser(TypedDict):
    id: int
    login: str
    name: str | None
    avatar_url: str | None


def _callback_url(settings: Settings) -> str:
    return f"{settings.public_api_url}/auth/callback"


def _secure(settings: Settings) -> bool:
    return settings.public_api_url.startswith("https://")


def _require_sign_in(settings: Settings) -> None:
    if not sign_in_enabled(settings):
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "Sign-in is off. Set GITHUB_CLIENT_ID and GITHUB_CLIENT_SECRET to turn it on.",
        )


@router.get("/me")
def me(request: Request, db: Db, settings: SettingsDep) -> MeOut:
    if not sign_in_enabled(settings):
        return MeOut(sign_in_enabled=False, user=UserOut.model_validate(local_user(db)))
    user = signed_in_user(request, db, settings)
    return MeOut(sign_in_enabled=True, user=UserOut.model_validate(user) if user else None)


@router.get("/login")
def login(settings: SettingsDep) -> RedirectResponse:
    _require_sign_in(settings)
    state = secrets.token_urlsafe(24)
    query = urlencode(
        {
            "client_id": settings.github_client_id,
            "redirect_uri": _callback_url(settings),
            "state": state,
            "allow_signup": "true",
        }
    )
    response = RedirectResponse(f"{GITHUB_AUTHORIZE}?{query}")
    response.set_cookie(
        STATE_COOKIE,
        state,
        max_age=STATE_MAX_AGE,
        httponly=True,
        samesite="lax",  # sent on GitHub's redirect back, which is a top-level navigation
        secure=_secure(settings),
    )
    return response


@router.get("/callback")
def callback(
    request: Request,
    db: Db,
    settings: SettingsDep,
    http: OAuthHttp,
    code: str = "",
    state: str = "",
    error: str = "",
) -> RedirectResponse:
    _require_sign_in(settings)
    if error:  # the person clicked "Cancel" on GitHub
        return RedirectResponse(f"{settings.web_url}/?signin=cancelled")
    expected = request.cookies.get(STATE_COOKIE, "")
    if not code or not expected or not secrets.compare_digest(state, expected):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Sign-in expired. Try signing in again.")

    profile = _github_profile(http, settings, code)
    user = db.scalar(select(User).where(User.github_id == profile["id"]))
    if user is None:
        user = User(github_id=profile["id"], login=profile["login"])
        db.add(user)
    user.login = profile["login"]
    user.name = profile["name"]
    user.avatar_url = profile["avatar_url"]
    db.commit()
    claim_local_data(db, user)
    log.info("%s signed in", user.login)

    response = RedirectResponse(f"{settings.web_url}/dashboard")
    response.delete_cookie(STATE_COOKIE)
    response.set_cookie(
        SESSION_COOKIE,
        create_session(settings, user.id),
        max_age=int(settings.session_lifetime.total_seconds()),
        httponly=True,  # page scripts can't read it, so injected scripts can't steal it
        samesite="lax",
        secure=_secure(settings),
    )
    return response


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout() -> Response:
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    response.delete_cookie(SESSION_COOKIE)
    return response


def _github_profile(http: httpx.Client, settings: Settings, code: str) -> _GitHubUser:
    assert settings.github_client_secret is not None  # checked by _require_sign_in
    try:
        token_response = http.post(
            GITHUB_TOKEN,
            data={
                "client_id": settings.github_client_id,
                "client_secret": settings.github_client_secret.get_secret_value(),
                "code": code,
                "redirect_uri": _callback_url(settings),
            },
            headers={"Accept": "application/json"},
        )
        token = token_response.json().get("access_token") if token_response.is_success else None
        if not token:
            # GitHub answers 200 with {"error": ...} for a used or expired code.
            log.warning("GitHub refused the sign-in code: %s", token_response.text[:200])
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, "GitHub refused the sign-in. Try again."
            )
        user_response = http.get(
            f"{GITHUB_API}/user",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "User-Agent": "devassist",
            },
        )
    except httpx.TransportError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Could not reach GitHub") from exc
    if user_response.is_error:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Could not read your GitHub profile")
    profile: _GitHubUser = user_response.json()
    return profile
