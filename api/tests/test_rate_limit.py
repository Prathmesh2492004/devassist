"""Hourly limits per user on asking, reviewing and indexing."""

import pytest
import redis
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.auth import LOCAL_USER_GITHUB_ID
from app.config import Settings, get_settings
from app.models import Repo, RepoStatus, User
from app.rate_limit import WINDOW_SECONDS, Limit, MemoryCounter, check

HOUR_START = 1_800_000_000 - 1_800_000_000 % WINDOW_SECONDS


def test_allows_up_to_the_limit_then_refuses_with_retry_after() -> None:
    counter = MemoryCounter()
    limit = Limit("questions", 2)
    check(counter, 1, limit, now=HOUR_START + 10)
    check(counter, 1, limit, now=HOUR_START + 20)

    with pytest.raises(HTTPException) as refused:
        check(counter, 1, limit, now=HOUR_START + 30 * 60)

    assert refused.value.status_code == 429
    assert refused.value.headers == {"Retry-After": str(30 * 60 + 1)}
    assert "limit of 2 questions an hour" in refused.value.detail
    assert "about 30 min" in refused.value.detail


def test_counts_each_user_action_and_hour_separately() -> None:
    counter = MemoryCounter()
    one = Limit("questions", 1)
    check(counter, 1, one, now=HOUR_START)
    check(counter, 2, one, now=HOUR_START)  # another user
    check(counter, 1, Limit("reviews", 1), now=HOUR_START)  # another action
    check(counter, 1, one, now=HOUR_START + WINDOW_SECONDS)  # the next hour


def test_zero_turns_a_limit_off() -> None:
    counter = MemoryCounter()
    for _ in range(100):
        check(counter, 1, Limit("questions", 0))
    assert counter.counts == {}


def test_lets_requests_through_when_redis_is_down() -> None:
    class Down:
        def hit(self, key: str, window_seconds: int) -> int:
            raise redis.ConnectionError("refused")

    check(Down(), 1, Limit("questions", 1))  # no exception


def _limits(client: TestClient, **per_hour: int) -> None:
    app = client.app
    assert isinstance(app, FastAPI)
    settings = Settings(**per_hour)  # type: ignore[arg-type]
    app.dependency_overrides[get_settings] = lambda: settings


def test_adding_repos_is_limited(client: TestClient, enqueued: list[int]) -> None:
    _limits(client, repos_per_hour=2)

    statuses = [
        client.post("/repos", json={"full_name": f"octocat/repo-{n}"}).status_code for n in range(3)
    ]

    assert statuses == [201, 201, 429]
    assert len(enqueued) == 2
    assert "Retry-After" in client.post("/repos", json={"full_name": "a/b"}).headers


def test_reviews_are_limited(client: TestClient, db: Session) -> None:
    repo = Repo(owner=User(github_id=LOCAL_USER_GITHUB_ID, login="local-dev"),
                full_name="octocat/shop", status=RepoStatus.READY)  # fmt: skip
    db.add(repo)
    db.commit()
    _limits(client, reviews_per_hour=1)

    first = client.post(f"/repos/{repo.id}/reviews", json={"pr_number": 1})
    second = client.post(f"/repos/{repo.id}/reviews", json={"pr_number": 2})

    assert (first.status_code, second.status_code) == (202, 429)
    assert "limit of 1 reviews an hour" in second.json()["detail"]
