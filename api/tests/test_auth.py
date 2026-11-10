"""Signing in with GitHub, sessions, and keeping strangers out through the tunnel."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import (
    LOCAL_USER_GITHUB_ID,
    SESSION_COOKIE,
    create_session,
    read_session,
    session_key,
)
from app.config import Settings, get_settings
from app.models import Conversation, Repo, RepoStatus, User
from app.routes.auth import STATE_COOKIE, get_oauth_http

PROFILE = {"id": 4242, "login": "octocat", "name": "Mona", "avatar_url": "https://x/a.png"}


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        github_client_id="Iv1.abc",
        github_client_secret="shh",
        github_app_file=str(tmp_path / "github-app.json"),
    )


def _use(client: TestClient, settings: Settings, github: httpx.MockTransport | None = None) -> None:
    app = client.app
    assert isinstance(app, FastAPI)
    app.dependency_overrides[get_settings] = lambda: settings
    if github is not None:
        app.dependency_overrides[get_oauth_http] = lambda: httpx.Client(transport=github)


def _github(seen: list[httpx.Request] | None = None, token: str = "gho_x") -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        if request.url.path == "/login/oauth/access_token":
            body = {"access_token": token} if token else {"error": "bad_verification_code"}
            return httpx.Response(200, json=body)
        assert request.headers["Authorization"] == f"Bearer {token}"
        return httpx.Response(200, json=PROFILE)

    return httpx.MockTransport(handler)


def _sign_in(client: TestClient) -> Any:  # TestClient's own response type
    login = client.get("/auth/login", follow_redirects=False)
    state = parse_qs(urlparse(login.headers["location"]).query)["state"][0]
    return client.get(
        "/auth/callback", params={"code": "c0de", "state": state}, follow_redirects=False
    )


# Sessions


def test_a_session_names_its_user_and_cant_be_forged(settings: Settings) -> None:
    token = create_session(settings, 7)
    assert read_session(settings, token) == 7

    other = Settings(
        session_secret="a-different-key-that-is-long-enough-for-hs256",
        github_app_file=settings.github_app_file,
    )
    assert read_session(other, token) is None
    assert read_session(settings, token[:-2] + "xx") is None
    assert read_session(settings, "not a token") is None


def test_sessions_expire(settings: Settings) -> None:
    old = datetime.now(UTC) - settings.session_lifetime - timedelta(minutes=1)
    assert read_session(settings, create_session(settings, 7, now=old)) is None


def test_the_signing_key_is_made_once_and_kept(settings: Settings, tmp_path: Path) -> None:
    first = session_key(settings)
    assert len(first) > 40
    assert session_key(settings) == first
    assert (tmp_path / "session-key").read_text() == first


# Without sign-in configured


def test_without_sign_in_everyone_is_the_local_user(client: TestClient) -> None:
    me = client.get("/auth/me").json()
    assert me == {
        "sign_in_enabled": False,
        "user": {"login": "local-dev", "name": "Local developer", "avatar_url": None},
    }
    assert client.get("/repos").status_code == 200
    assert client.get("/auth/login").status_code == 404


# With sign-in


def test_signed_out_requests_are_refused(client: TestClient, settings: Settings) -> None:
    _use(client, settings)

    assert client.get("/repos").status_code == 401
    assert client.get("/auth/me").json() == {"sign_in_enabled": True, "user": None}


def test_login_sends_you_to_github_with_a_state_to_check(
    client: TestClient, settings: Settings
) -> None:
    _use(client, settings)

    res = client.get("/auth/login", follow_redirects=False)

    url = urlparse(res.headers["location"])
    query = parse_qs(url.query)
    assert (url.netloc, url.path) == ("github.com", "/login/oauth/authorize")
    assert query["client_id"] == ["Iv1.abc"]
    assert query["redirect_uri"] == ["http://localhost:8000/auth/callback"]
    assert query["state"][0] == res.cookies[STATE_COOKIE]


def test_signing_in_creates_the_user_and_a_session(
    client: TestClient, settings: Settings, db: Session
) -> None:
    seen: list[httpx.Request] = []
    _use(client, settings, _github(seen))

    res = _sign_in(client)

    assert res.status_code == 307
    assert res.headers["location"] == "http://localhost:3000/dashboard"
    user = db.scalar(select(User).where(User.github_id == 4242))
    assert user is not None and (user.login, user.name) == ("octocat", "Mona")
    assert read_session(settings, res.cookies[SESSION_COOKIE]) == user.id
    assert "httponly" in res.headers["set-cookie"].lower()
    assert b"shh" in seen[0].content  # the client secret goes to GitHub, and only there
    me = client.get("/auth/me").json()
    assert me["user"]["login"] == "octocat"
    assert client.get("/repos").status_code == 200


def test_signing_in_again_updates_the_profile(
    client: TestClient, settings: Settings, db: Session
) -> None:
    db.add(User(github_id=4242, login="old-name"))
    db.commit()
    _use(client, settings, _github())

    _sign_in(client)

    users = db.scalars(select(User).where(User.github_id == 4242)).all()
    assert [u.login for u in users] == ["octocat"]


def test_the_first_sign_in_takes_over_the_local_users_repos(
    client: TestClient, settings: Settings, db: Session
) -> None:
    local = User(github_id=LOCAL_USER_GITHUB_ID, login="local-dev")
    repo = Repo(owner=local, full_name="pallets/flask", status=RepoStatus.READY)
    db.add(repo)
    db.flush()
    db.add(Conversation(repo_id=repo.id, owner_id=local.id, title="Where is routing?"))
    db.commit()
    _use(client, settings, _github())

    _sign_in(client)

    assert [r["full_name"] for r in client.get("/repos").json()] == ["pallets/flask"]
    assert len(client.get(f"/repos/{repo.id}/conversations").json()) == 1
    db.refresh(local)
    assert local.repos == []


@pytest.mark.parametrize("state", ["forged", ""])
def test_a_callback_without_the_matching_state_is_refused(
    client: TestClient, settings: Settings, state: str
) -> None:
    _use(client, settings, _github())
    client.get("/auth/login", follow_redirects=False)

    res = client.get("/auth/callback", params={"code": "c0de", "state": state})

    assert res.status_code == 400
    assert SESSION_COOKIE not in res.cookies


def test_a_refused_code_is_a_readable_error(client: TestClient, settings: Settings) -> None:
    _use(client, settings, _github(token=""))
    res = _sign_in(client)
    assert res.status_code == 400
    assert "refused" in res.json()["detail"]


def test_cancelling_on_github_goes_back_home(client: TestClient, settings: Settings) -> None:
    _use(client, settings)
    res = client.get("/auth/callback", params={"error": "access_denied"}, follow_redirects=False)
    assert res.headers["location"] == "http://localhost:3000/?signin=cancelled"


def test_signing_out_ends_the_session(client: TestClient, settings: Settings) -> None:
    _use(client, settings, _github())
    _sign_in(client)

    assert client.post("/auth/logout").status_code == 204
    assert client.get("/repos").status_code == 401


# The public tunnel


@pytest.mark.parametrize(
    ("path", "allowed"),
    [("/repos", False), ("/github-app/setup", False), ("/health", True)],
)
def test_through_the_tunnel_only_the_webhook_and_health_are_open(
    client: TestClient, path: str, allowed: bool
) -> None:
    res = client.get(path, headers={"CF-Ray": "8a1b2c3d4e5f-BOM"})
    assert (res.status_code != 403) is allowed
    assert client.get(path).status_code != 403  # the same request from this machine is fine


def test_the_webhook_is_reachable_through_the_tunnel(client: TestClient) -> None:
    res = client.post("/webhooks/github", content=b"{}", headers={"CF-Ray": "8a1b-BOM"})
    assert res.status_code != 403  # it gets as far as the signature check
