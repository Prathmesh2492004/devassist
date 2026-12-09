from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.auth import LOCAL_USER_GITHUB_ID
from app.models import Conversation, Message, Repo, RepoStatus, Review, ReviewStatus, User
from app.routes.metrics import SCORES_FILE, daily_usage, load_scores, percentile

NOW = datetime.now(UTC)


@pytest.fixture
def repo(db: Session) -> Repo:
    user = User(github_id=LOCAL_USER_GITHUB_ID, login="local-dev")
    repo = Repo(
        owner=user,
        full_name="octocat/shop",
        status=RepoStatus.READY,
        chunk_count=120,
        embedding_tokens=50_000,
    )
    db.add(repo)
    db.commit()
    return repo


def _answer(
    conversation: Conversation,
    latency_ms: int,
    model: str = "qwen2.5-coder:3b",
    error: str | None = None,
    days_ago: int = 0,
) -> Message:
    return Message(
        conversation=conversation,
        role="assistant",
        content="",
        model=model,
        input_tokens=1000,
        output_tokens=200,
        latency_ms=latency_ms,
        error=error,
        created_at=NOW - timedelta(days=days_ago),
    )


def test_counts_questions_reviews_and_repos(client: TestClient, repo: Repo, db: Session) -> None:
    chat = Conversation(repo_id=repo.id, owner_id=repo.owner_id, title="Where is checkout?")
    db.add(chat)
    db.add(Message(conversation=chat, role="user", content="Where is checkout?"))
    for latency in (2000, 4000, 6000):
        db.add(_answer(chat, latency))
    db.add(_answer(chat, 9000, model="claude-sonnet-5-5"))
    db.add(_answer(chat, 1000, error="Could not reach Ollama"))
    db.add(_answer(chat, 3000, days_ago=40))  # outside the default 30 days
    db.add(
        Review(
            repo_id=repo.id,
            pr_number=7,
            status=ReviewStatus.DONE,
            findings=[
                {"path": "a.py", "line": 1, "severity": "bug", "comment": "", "source": "rule"},
                {"path": "a.py", "line": 5, "severity": "risk", "comment": "", "source": "model"},
            ],
            input_tokens=3000,
            output_tokens=300,
            github_review_url="https://github.com/octocat/shop/pull/7#pullrequestreview-1",
            created_at=NOW - timedelta(seconds=90),
            finished_at=NOW,
        )
    )
    db.add(Review(repo_id=repo.id, pr_number=8, status=ReviewStatus.FAILED, error="boom"))
    db.commit()

    res = client.get("/metrics")

    assert res.status_code == 200, res.text
    body = res.json()
    questions = body["questions"]
    assert (questions["total"], questions["failed"]) == (5, 1)
    assert questions["latency_median_ms"] == 5000  # 2, 4, 6 and 9 s; the failure is left out
    assert questions["latency_p90_ms"] == 9000
    assert (questions["input_tokens"], questions["output_tokens"]) == (4000, 800)
    assert [m["model"] for m in questions["by_model"]] == ["qwen2.5-coder:3b", "claude-sonnet-5-5"]
    assert questions["by_model"][0]["answers"] == 3

    reviews = body["reviews"]
    assert (reviews["total"], reviews["done"], reviews["failed"]) == (2, 1, 1)
    assert (reviews["findings"], reviews["rule_findings"], reviews["model_findings"]) == (2, 1, 1)
    assert reviews["posted_to_github"] == 1
    assert reviews["duration_median_s"] == pytest.approx(90)

    assert body["repos"] == {"total": 1, "ready": 1, "chunks": 120, "embedding_tokens": 50_000}
    assert len(body["daily"]) == 30
    assert body["daily"][-1]["questions"] == 5
    assert body["daily"][-1]["reviews"] == 2


def test_counts_only_the_signed_in_users_data(client: TestClient, repo: Repo, db: Session) -> None:
    other = User(github_id=99, login="someone-else")
    other_repo = Repo(owner=other, full_name="someone/else", status=RepoStatus.READY)
    db.add(other_repo)
    db.flush()
    chat = Conversation(repo_id=other_repo.id, owner_id=other.id, title="Hi")
    db.add(_answer(chat, 1000))
    db.add(Review(repo_id=other_repo.id, pr_number=1, status=ReviewStatus.DONE))
    db.commit()

    body = client.get("/metrics").json()

    assert body["questions"]["total"] == 0
    assert body["reviews"]["total"] == 0
    assert body["repos"]["total"] == 1


def test_empty_account_has_no_latency(client: TestClient, repo: Repo) -> None:
    body = client.get("/metrics?days=7").json()

    assert body["days"] == 7
    assert body["questions"]["latency_median_ms"] is None
    assert body["reviews"]["duration_median_s"] is None
    assert [d["questions"] for d in body["daily"]] == [0] * 7


def test_rejects_a_period_out_of_range(client: TestClient, repo: Repo) -> None:
    assert client.get("/metrics?days=0").status_code == 422
    assert client.get("/metrics?days=1000").status_code == 422


def test_includes_the_committed_evaluation_scores(client: TestClient, repo: Repo) -> None:
    evaluation = client.get("/metrics").json()["evaluation"]

    assert evaluation == load_scores(SCORES_FILE)
    assert evaluation["retrieval"]["found_at_8"] >= 0.9


def test_missing_scores_file_gives_none(tmp_path: Path) -> None:
    assert load_scores(tmp_path / "missing.json") is None


def test_percentile_uses_nearest_rank() -> None:
    assert percentile([], 0.9) is None
    assert percentile([5.0], 0.9) == 5.0
    assert percentile([float(n) for n in range(1, 11)], 0.9) == 9.0
    assert percentile([float(n) for n in range(1, 11)], 0.5) == 5.0


def test_daily_usage_fills_quiet_days() -> None:
    days = daily_usage([], [], date(2026, 1, 30), date(2026, 2, 2))

    assert [d.date for d in days] == [
        date(2026, 1, 30),
        date(2026, 1, 31),
        date(2026, 2, 1),
        date(2026, 2, 2),
    ]
    assert all(d.questions == 0 and d.latency_median_ms is None for d in days)
