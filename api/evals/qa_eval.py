"""Measure how well DevAssist finds and answers questions about code (cases in qa_cases.py).

Three commands, all using the production code in app/ingest and app/qa:

    python -m evals.qa_eval build      # clone the pinned repo, chunk and embed it, save a fixture
    python -m evals.qa_eval retrieval  # load the fixture into Postgres, score the search
    python -m evals.qa_eval answers    # also write answers with the configured model, score them

`build` and `answers` need the embedding model (Ollama by default); `answers` also needs the
answer model. `retrieval` needs only Postgres: the fixture stores the chunk and question
vectors, so search quality can be checked in CI on every push without any model.
(tests/test_qa_retrieval.py runs it as a test with a minimum score.)

Scores:
- Retrieval: a question is "found at k" when a chunk from one of its expected files is among
  the first k results. MRR is the mean of 1 / rank of the first such chunk.
- Answers: an answer is correct when it matches every expected fact. A citation is valid when
  its path is one of the excerpts the model was given and its lines fall inside that excerpt.
"""

import argparse
import base64
import gzip
import json
import re
import statistics
import struct
import sys
import tempfile
import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.ingest.chunker import chunk_file
from app.ingest.embedder import build_embedder, iter_batches
from app.ingest.files import iter_source_files
from app.ingest.git import clone_repo
from app.ingest.pipeline import _embedding_text
from app.models import Chunk, Repo, RepoStatus, User
from app.qa.answer import (
    SYSTEM_PROMPT,
    AnswerError,
    build_answerer,
    build_messages,
    collect,
    select_sources,
)
from app.qa.search import SearchHit, hybrid_search
from evals.qa_cases import CASES, COMMIT, REF, REPO, QACase

DATA_DIR = Path(__file__).parent / "data"
RESULTS_DIR = Path(__file__).parent / "results"
SCORES_FILE = Path(__file__).parent / "scores.json"
FIXTURE = DATA_DIR / f"{REPO.replace('/', '__')}-{REF}.json.gz"
EVAL_GITHUB_ID = -1  # a user no real GitHub account can have
CITATION = re.compile(r"\[([^\[\]\s:]+):(\d+)(?:-(\d+))?\]")
SEARCH_LIMIT = 8


# ---- Fixture: chunks and vectors, stored so the search can be scored without a model ----


def _pack(vector: Sequence[float]) -> str:
    """Half-precision floats, base64: a quarter of the JSON size, and ranking barely changes."""
    return base64.b64encode(struct.pack(f"<{len(vector)}e", *vector)).decode()


def _unpack(data: str) -> list[float]:
    raw = base64.b64decode(data)
    return list(struct.unpack(f"<{len(raw) // 2}e", raw))


def build_fixture(path: Path = FIXTURE) -> None:
    settings = get_settings()
    embedder = build_embedder(settings)
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="devassist-eval-") as tmp:
        checkout = Path(tmp) / "repo"
        cloned = clone_repo(REPO, REF, checkout, timeout=settings.clone_timeout_seconds)
        if cloned.sha != COMMIT:
            sys.exit(f"{REPO}@{REF} is now {cloned.sha}, expected {COMMIT}; update qa_cases.py")
        chunks = [
            chunk
            for source in iter_source_files(
                checkout, max_file_bytes=settings.max_file_bytes, max_files=settings.max_files
            )
            for chunk in chunk_file(source.path, source.language, source.text)
        ]
    print(f"{len(chunks)} chunks; embedding with {embedder.model_name}...")

    texts = [_embedding_text(c.path, c.symbol, c.content) for c in chunks]
    vectors: list[list[float]] = []
    for _, batch in iter_batches(texts, embedder.batch_items, embedder.batch_chars):
        vectors.extend(embedder.embed_documents(batch).vectors)
        print(f"  {len(vectors)}/{len(texts)}", end="\r")
    queries = [_pack(embedder.embed_query(case.question)) for case in CASES]

    fixture = {
        "repo": REPO,
        "ref": REF,
        "commit": COMMIT,
        "embedding_model": embedder.model_name,
        "questions": [case.question for case in CASES],
        "query_vectors": queries,
        "chunks": [
            {
                "path": c.path,
                "language": c.language,
                "kind": c.kind,
                "symbol": c.symbol,
                "start_line": c.start_line,
                "end_line": c.end_line,
                "content": c.content,
                "vector": _pack(v),
            }
            for c, v in zip(chunks, vectors, strict=True)
        ],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as f:
        json.dump(fixture, f, separators=(",", ":"))
    size = path.stat().st_size / 1_000_000
    print(f"\nSaved {path.name} ({size:.1f} MB) in {time.monotonic() - started:.0f} s")


def load_fixture(path: Path = FIXTURE) -> dict[str, object]:
    with gzip.open(path, "rt", encoding="utf-8") as f:
        fixture: dict[str, object] = json.load(f)
    if fixture["questions"] != [case.question for case in CASES]:
        raise ValueError("The questions changed since the fixture was built; run `build` again")
    return fixture


def store_fixture(db: Session, fixture: dict[str, object]) -> Repo:
    """Insert the fixture as a ready, indexed repo owned by a dedicated eval user."""
    user = db.scalar(select(User).where(User.github_id == EVAL_GITHUB_ID))
    if user is None:
        user = User(github_id=EVAL_GITHUB_ID, login="devassist-eval")
        db.add(user)
    old = db.scalar(select(Repo).where(Repo.owner == user, Repo.full_name == fixture["repo"]))
    if old is not None:
        db.execute(delete(Chunk).where(Chunk.repo_id == old.id))
        db.delete(old)
        db.flush()

    chunks: list[dict[str, object]] = fixture["chunks"]  # type: ignore[assignment]
    repo = Repo(
        owner=user,
        full_name=str(fixture["repo"]),
        default_branch=str(fixture["ref"]),
        status=RepoStatus.READY,
        progress=100,
        chunk_count=len(chunks),
        embedding_model=str(fixture["embedding_model"]),
        last_indexed_sha=str(fixture["commit"]),
    )
    db.add(repo)
    db.flush()
    db.add_all(
        Chunk(
            repo_id=repo.id,
            commit_sha=str(fixture["commit"]),
            embedding=_unpack(str(c["vector"])),
            **{k: v for k, v in c.items() if k != "vector"},
        )
        for c in chunks
    )
    db.commit()
    return repo


# ---- Retrieval ----


@dataclass
class RetrievalResult:
    question: str
    rank: int | None  # 1-based rank of the first chunk from an expected file
    top_paths: list[str]


@dataclass
class RetrievalReport:
    found_at_1: float
    found_at_3: float
    found_at_8: float
    mrr: float
    cases: list[RetrievalResult] = field(default_factory=list)

    def summary(self) -> str:
        return (
            f"found at 1: {self.found_at_1:.0%}  at 3: {self.found_at_3:.0%}  "
            f"at 8: {self.found_at_8:.0%}  MRR: {self.mrr:.2f}"
        )


def _first_rank(hits: Sequence[SearchHit], case: QACase) -> int | None:
    for rank, hit in enumerate(hits, start=1):
        if hit.chunk.path in case.paths:
            return rank
    return None


def score_retrieval(db: Session, repo: Repo, fixture: dict[str, object]) -> RetrievalReport:
    queries: list[str] = fixture["query_vectors"]  # type: ignore[assignment]
    results = []
    for case, packed in zip(CASES, queries, strict=True):
        hits = hybrid_search(db, repo.id, case.question, _unpack(packed), limit=SEARCH_LIMIT)
        results.append(
            RetrievalResult(case.question, _first_rank(hits, case), [h.chunk.path for h in hits])
        )

    def found_at(k: int) -> float:
        return sum(1 for r in results if r.rank is not None and r.rank <= k) / len(results)

    mrr = sum(1 / r.rank for r in results if r.rank is not None) / len(results)
    return RetrievalReport(found_at(1), found_at(3), found_at(8), mrr, results)


# ---- Answers ----


@dataclass
class AnswerResult:
    question: str
    correct: bool
    missing_facts: list[str]
    citations: int
    valid_citations: int
    latency_s: float
    input_tokens: int
    output_tokens: int
    answer: str
    error: str | None = None


def check_citations(answer: str, hits: Sequence[SearchHit]) -> tuple[int, int]:
    """(citations, valid ones): a valid citation names an excerpt and stays inside its lines."""
    found = CITATION.findall(answer)
    valid = 0
    for path, start, end in found:
        first, last = int(start), int(end or start)
        if any(
            h.chunk.path == path and h.chunk.start_line <= first <= last <= h.chunk.end_line
            for h in hits
        ):
            valid += 1
    return len(found), valid


def missing_facts(answer: str, case: QACase) -> list[str]:
    return [fact for fact in case.facts if not re.search(fact, answer, re.IGNORECASE)]


def score_answers(
    db: Session, repo: Repo, fixture: dict[str, object]
) -> tuple[str, list[AnswerResult]]:
    """The answer model's name and one result per case."""
    settings = get_settings()
    answerer = build_answerer(settings)
    queries: list[str] = fixture["query_vectors"]  # type: ignore[assignment]
    system = SYSTEM_PROMPT.format(repo=repo.full_name)
    results = []
    for n, (case, packed) in enumerate(zip(CASES, queries, strict=True), start=1):
        hits = select_sources(
            hybrid_search(
                db, repo.id, case.question, _unpack(packed), limit=settings.answer_sources
            ),
            settings.answer_source_chars,
        )
        messages = build_messages(case.question, hits, [])
        # A local model server can crash under memory pressure and restart: retry once, then
        # count the question as wrong and go on rather than lose the whole run.
        for attempt in range(2):
            started = time.monotonic()
            try:
                answer, done = collect(answerer.stream(system, messages))
                error = None
                break
            except AnswerError as exc:
                answer, done, error = "", None, str(exc)
                if attempt == 0:
                    time.sleep(5)
        latency = time.monotonic() - started
        missing = missing_facts(answer, case)
        cited, valid = check_citations(answer, hits)
        results.append(
            AnswerResult(
                case.question,
                not missing,
                missing,
                cited,
                valid,
                round(latency, 2),
                done.input_tokens if done else 0,
                done.output_tokens if done else 0,
                answer,
                error,
            )
        )
        mark = "ERR " if error else "ok  " if not missing else "MISS"
        print(f"{n:2} {mark} {latency:5.1f}s {case.question}")
    return answerer.model, results


# ---- Command line ----


def _session() -> Session:
    return Session(create_engine(get_settings().database_url))


def _record_scores(report: dict[str, Any]) -> None:
    """Update evals/scores.json, which is committed and shown on the web app's metrics page."""
    scores: dict[str, Any] = (
        json.loads(SCORES_FILE.read_text(encoding="utf-8")) if SCORES_FILE.exists() else {}
    )
    today = datetime.now(UTC).date().isoformat()
    retrieval = report["retrieval"]
    scores.update(repo=REPO, ref=REF, questions=len(CASES))
    scores["retrieval"] = {
        "embedding_model": report["embedding_model"],
        "found_at_1": round(retrieval["found_at_1"], 2),
        "found_at_3": round(retrieval["found_at_3"], 2),
        "found_at_8": round(retrieval["found_at_8"], 2),
        "mrr": round(retrieval["mrr"], 2),
        "measured_on": today,
    }
    if "answers" in report:
        answers = report["answers"]
        scores["answers"] = {
            "model": answers["model"],
            "answered": len(answers["cases"]),
            "correct": sum(1 for c in answers["cases"] if c["correct"]),
            "latency_median_s": round(answers["latency_median_s"], 1),
            "measured_on": today,
        }
    SCORES_FILE.write_text(json.dumps(scores, indent=2) + "\n", encoding="utf-8")
    print(f"Updated {SCORES_FILE.name}")


def _save(name: str, report: dict[str, object]) -> Path:
    RESULTS_DIR.mkdir(exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    path = RESULTS_DIR / f"{name}-{stamp}.json"
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return path


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["build", "retrieval", "answers"])
    args = parser.parse_args(argv)

    if args.command == "build":
        build_fixture()
        return

    fixture = load_fixture()
    with _session() as db:
        repo = store_fixture(db, fixture)
        retrieval = score_retrieval(db, repo, fixture)
        print(f"Retrieval ({len(CASES)} questions): {retrieval.summary()}")
        for r in retrieval.cases:
            if r.rank is None:
                print(f"  not found: {r.question}  (got {', '.join(dict.fromkeys(r.top_paths))})")
        report: dict[str, object] = {
            "repo": fixture["repo"],
            "commit": fixture["commit"],
            "embedding_model": fixture["embedding_model"],
            "retrieval": asdict(retrieval),
        }
        if args.command == "answers":
            model, answers = score_answers(db, repo, fixture)
            correct = sum(a.correct for a in answers) / len(answers)
            cited = sum(a.citations for a in answers)
            valid = sum(a.valid_citations for a in answers) / cited if cited else 0.0
            latencies = sorted(a.latency_s for a in answers if not a.error)
            report["answers"] = {
                "model": model,
                "correct": correct,
                "valid_citations": valid,
                "answers_with_citations": sum(1 for a in answers if a.citations) / len(answers),
                "errors": sum(1 for a in answers if a.error),
                "latency_median_s": statistics.median(latencies),
                "latency_p90_s": latencies[int(len(latencies) * 0.9) - 1],
                "input_tokens": sum(a.input_tokens for a in answers),
                "output_tokens": sum(a.output_tokens for a in answers),
                "cases": [asdict(a) for a in answers],
            }
            print(
                f"Answers: {correct:.0%} correct, {valid:.0%} of citations valid, "
                f"median {report['answers']['latency_median_s']:.1f} s"  # type: ignore[index]
            )
        print(f"Saved {_save(args.command, report)}")
        _record_scores(report)


if __name__ == "__main__":
    main()
