"""Usage and quality numbers for the dashboard: questions, reviews, speed, tokens and the
latest evaluation scores.

Everything is scoped to the signed-in user and computed from rows the app already stores
(each answer records its model, tokens and latency; each review its findings and timing).
"""

import json
import math
import statistics
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import CurrentUser
from app.db import get_db
from app.models import Conversation, Message, Repo, RepoStatus, Review, ReviewStatus
from app.schemas import (
    DailyUsage,
    MetricsOut,
    ModelUsage,
    QuestionMetrics,
    RepoMetrics,
    ReviewMetrics,
)

router = APIRouter(tags=["metrics"])

Db = Annotated[Session, Depends(get_db)]

# Written by `python -m evals.qa_eval` and committed, so the dashboard shows the latest scores.
SCORES_FILE = Path(__file__).resolve().parents[2] / "evals" / "scores.json"


def percentile(values: list[float], fraction: float) -> float | None:
    """Nearest-rank percentile: the smallest value with `fraction` of the values at or below."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(len(ordered) * fraction))
    return ordered[rank - 1]


def _median(values: list[float]) -> float | None:
    return statistics.median(values) if values else None


def load_scores(path: Path = SCORES_FILE) -> dict[str, Any] | None:
    try:
        scores: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return scores


def question_metrics(answers: list[Message]) -> QuestionMetrics:
    ok = [m for m in answers if not m.error]
    latencies = [float(m.latency_ms) for m in ok if m.latency_ms is not None]
    by_model: dict[str, list[Message]] = defaultdict(list)
    for m in ok:
        by_model[m.model or "unknown"].append(m)
    return QuestionMetrics(
        total=len(answers),
        failed=len(answers) - len(ok),
        latency_median_ms=_median(latencies),
        latency_p90_ms=percentile(latencies, 0.9),
        input_tokens=sum(m.input_tokens or 0 for m in ok),
        output_tokens=sum(m.output_tokens or 0 for m in ok),
        by_model=[
            ModelUsage(
                model=model,
                answers=len(rows),
                latency_median_ms=_median(
                    [float(m.latency_ms) for m in rows if m.latency_ms is not None]
                ),
                input_tokens=sum(m.input_tokens or 0 for m in rows),
                output_tokens=sum(m.output_tokens or 0 for m in rows),
            )
            for model, rows in sorted(by_model.items(), key=lambda item: -len(item[1]))
        ],
    )


def review_metrics(reviews: list[Review]) -> ReviewMetrics:
    done = [r for r in reviews if r.status == ReviewStatus.DONE]
    sources = Counter(str(f.get("source", "model")) for r in done for f in r.findings)
    durations = [
        (r.finished_at - r.created_at).total_seconds() for r in done if r.finished_at is not None
    ]
    return ReviewMetrics(
        total=len(reviews),
        done=len(done),
        failed=sum(1 for r in reviews if r.status == ReviewStatus.FAILED),
        findings=sum(sources.values()),
        rule_findings=sources["rule"],
        model_findings=sources["model"],
        posted_to_github=sum(1 for r in done if r.github_review_url),
        duration_median_s=_median(durations),
        input_tokens=sum(r.input_tokens for r in done),
        output_tokens=sum(r.output_tokens for r in done),
    )


def daily_usage(
    answers: list[Message], reviews: list[Review], first: date, last: date
) -> list[DailyUsage]:
    """One row per day from first to last, including days with no activity."""
    questions: dict[date, int] = Counter()
    latencies: dict[date, list[float]] = defaultdict(list)
    for m in answers:
        day = m.created_at.astimezone(UTC).date()
        questions[day] += 1
        if m.latency_ms is not None and not m.error:
            latencies[day].append(float(m.latency_ms))
    review_counts = Counter(r.created_at.astimezone(UTC).date() for r in reviews)
    days = (last - first).days + 1
    return [
        DailyUsage(
            date=day,
            questions=questions[day],
            reviews=review_counts[day],
            latency_median_ms=_median(latencies[day]),
        )
        for day in (first + timedelta(days=i) for i in range(days))
    ]


@router.get("/metrics")
def get_metrics(
    db: Db,
    user: CurrentUser,
    days: Annotated[int, Query(ge=1, le=365, description="How many days back to count")] = 30,
) -> MetricsOut:
    """Usage, speed and token counts for the signed-in user, and the latest eval scores."""
    now = datetime.now(UTC)
    last = now.date()
    first = last - timedelta(days=days - 1)
    since = datetime.combine(first, datetime.min.time(), tzinfo=UTC)

    answers = list(
        db.scalars(
            select(Message)
            .join(Conversation)
            .where(
                Conversation.owner_id == user.id,
                Message.role == "assistant",
                Message.created_at >= since,
            )
        )
    )
    reviews = list(
        db.scalars(
            select(Review).join(Repo).where(Repo.owner_id == user.id, Review.created_at >= since)
        )
    )
    repos = list(db.scalars(select(Repo).where(Repo.owner_id == user.id)))

    return MetricsOut(
        days=days,
        questions=question_metrics(answers),
        reviews=review_metrics(reviews),
        repos=RepoMetrics(
            total=len(repos),
            ready=sum(1 for r in repos if r.status == RepoStatus.READY),
            chunks=sum(r.chunk_count for r in repos),
            embedding_tokens=sum(r.embedding_tokens for r in repos),
        ),
        daily=daily_usage(answers, reviews, first, last),
        evaluation=load_scores(),
    )
