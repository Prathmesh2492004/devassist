"""Who is making a request: a GitHub user signed in with a session cookie, or the local user.

Sign-in is optional. Without GITHUB_CLIENT_ID and GITHUB_CLIENT_SECRET, DevAssist runs as a
single local user, so it works right after cloning. With them, every request needs a
session: a short JWT in an HttpOnly cookie, so page scripts can't read or leak it.
"""

import logging
import secrets
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_db
from app.models import Conversation, Repo, User

log = logging.getLogger(__name__)

SESSION_COOKIE = "devassist_session"
SESSION_KEY_FILE = "session-key"  # next to the saved GitHub App, also git-ignored
# Until someone signs in (or when sign-in is off), requests act as this local user.
LOCAL_USER_GITHUB_ID = 0

Db = Annotated[Session, Depends(get_db)]
SettingsDep = Annotated[Settings, Depends(get_settings)]


def sign_in_enabled(settings: Settings) -> bool:
    return bool(settings.github_client_id and settings.github_client_secret)


def session_key(settings: Settings) -> str:
    """The key that signs session cookies: SESSION_SECRET, else one generated and saved once."""
    if settings.session_secret:
        return settings.session_secret.get_secret_value()
    path = Path(settings.github_app_file).parent / SESSION_KEY_FILE
    try:
        return path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        key = secrets.token_urlsafe(48)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(key, encoding="utf-8")
        path.chmod(0o600)
        return key


def create_session(settings: Settings, user_id: int, now: datetime | None = None) -> str:
    issued = now or datetime.now(UTC)
    claims = {"sub": str(user_id), "iat": issued, "exp": issued + settings.session_lifetime}
    return jwt.encode(claims, session_key(settings), algorithm="HS256")


def read_session(settings: Settings, token: str) -> int | None:
    """The signed-in user's id, or None if the token is forged, expired or malformed."""
    try:
        claims = jwt.decode(token, session_key(settings), algorithms=["HS256"])
        return int(claims["sub"])
    except (jwt.InvalidTokenError, KeyError, ValueError):
        return None


def local_user(db: Session) -> User:
    user = db.scalar(select(User).where(User.github_id == LOCAL_USER_GITHUB_ID))
    if user is None:
        user = User(github_id=LOCAL_USER_GITHUB_ID, login="local-dev", name="Local developer")
        db.add(user)
        db.commit()
    return user


def signed_in_user(request: Request, db: Session, settings: Settings) -> User | None:
    token = request.cookies.get(SESSION_COOKIE)
    user_id = read_session(settings, token) if token else None
    return db.get(User, user_id) if user_id is not None else None


def get_current_user(request: Request, db: Db, settings: SettingsDep) -> User:
    if not sign_in_enabled(settings):
        return local_user(db)
    user = signed_in_user(request, db, settings)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in with GitHub to continue")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def claim_local_data(db: Session, user: User) -> int:
    """Give the local user's repos and conversations to the first real user who signs in.

    Without this, turning sign-in on would hide everything indexed before. Repos the user
    already has under the same name stay with the local user. Returns the repos moved.
    """
    local = db.scalar(select(User).where(User.github_id == LOCAL_USER_GITHUB_ID))
    if local is None or local.id == user.id:
        return 0
    taken = set(db.scalars(select(Repo.full_name).where(Repo.owner_id == user.id)))
    moved = 0
    for repo in db.scalars(select(Repo).where(Repo.owner_id == local.id)).all():
        if repo.full_name in taken:
            continue
        repo.owner = user  # through the relationship, so loaded collections stay correct
        for conversation in db.scalars(
            select(Conversation).where(Conversation.repo_id == repo.id)
        ).all():
            conversation.owner_id = user.id
        moved += 1
    # The empty local user stays: deleting it would cascade to any repo it still lists.
    db.commit()
    if moved:
        log.info("Moved %s repos from the local user to %s", moved, user.login)
    return moved
