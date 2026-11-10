"""Per-user limits on the expensive actions: asking, reviewing and indexing.

Each one ties up the model or the worker for seconds to minutes, so one person (or a script
stuck in a loop) could otherwise starve everyone else. Counts live in Redis, shared by every
API process, in fixed one-hour windows: simple and cheap, at the cost of allowing up to twice
the limit across a window boundary.

If Redis is down the request is let through: being unable to count is no reason to stop
people from working.
"""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated, Protocol

import redis
from fastapi import Depends, HTTPException, status

from app.auth import CurrentUser, SettingsDep
from app.config import get_settings

log = logging.getLogger(__name__)

WINDOW_SECONDS = 60 * 60


@dataclass(frozen=True)
class Limit:
    action: str  # "questions", "reviews" or "repos"
    per_hour: int  # 0 turns the limit off


class Counter(Protocol):
    def hit(self, key: str, window_seconds: int) -> int:
        """Count one more use of key in the current window; returns the count so far."""
        ...


class RedisCounter:
    def __init__(self, client: redis.Redis) -> None:
        self._redis = client

    def hit(self, key: str, window_seconds: int) -> int:
        pipe = self._redis.pipeline()
        pipe.incr(key)
        pipe.expire(key, window_seconds, nx=True)  # the window ends an hour after its first use
        count, _ = pipe.execute()
        return int(count)


class MemoryCounter:
    """For tests: the same counting, in a dict."""

    def __init__(self) -> None:
        self.counts: dict[str, int] = {}

    def hit(self, key: str, window_seconds: int) -> int:
        self.counts[key] = self.counts.get(key, 0) + 1
        return self.counts[key]


@lru_cache
def get_counter() -> Counter:
    url = get_settings().redis_url
    return RedisCounter(redis.Redis.from_url(url, socket_timeout=1, socket_connect_timeout=1))


def _window(now: float) -> tuple[int, int]:
    """The current window's number and the seconds until the next one starts."""
    number = int(now // WINDOW_SECONDS)
    return number, int((number + 1) * WINDOW_SECONDS - now) + 1


def check(counter: Counter, user_id: int, limit: Limit, now: float | None = None) -> None:
    if limit.per_hour <= 0:
        return
    number, retry_after = _window(now if now is not None else time.time())
    key = f"ratelimit:{limit.action}:{user_id}:{number}"
    try:
        count = counter.hit(key, WINDOW_SECONDS)
    except redis.RedisError as exc:
        log.warning("Rate limit not checked, Redis is unavailable: %s", exc)
        return
    if count > limit.per_hour:
        minutes = max(1, round(retry_after / 60))
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"You've reached the limit of {limit.per_hour} {limit.action} an hour. "
            f"Try again in about {minutes} min.",
            headers={"Retry-After": str(retry_after)},
        )


CounterDep = Annotated[Counter, Depends(get_counter)]


def limit_for(action: str) -> Callable[..., None]:
    """A route dependency that counts one use of `action` for the current user."""

    def dependency(user: CurrentUser, counter: CounterDep, settings: SettingsDep) -> None:
        per_hour = {
            "questions": settings.questions_per_hour,
            "reviews": settings.reviews_per_hour,
            "repos": settings.repos_per_hour,
        }[action]
        check(counter, user.id, Limit(action, per_hour))

    return dependency


QuestionLimit = Depends(limit_for("questions"))
ReviewLimit = Depends(limit_for("reviews"))
RepoLimit = Depends(limit_for("repos"))
