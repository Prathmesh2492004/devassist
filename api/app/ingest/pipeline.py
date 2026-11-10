"""Index one repository: clone → parse into chunks → embed → store.

Progress is written to the repos row after each stage so the dashboard can show it live.
The new chunks replace the old ones in a single transaction, so search never sees a
half-indexed repository.

Re-indexing is incremental. Embedding is the slow step, and most code doesn't change
between two commits, so a chunk whose text (path, symbol and code) is exactly the same as
one already stored keeps its old vector, copied inside the database. Only new and edited
code is embedded. Vectors are reused only when the embedding model is the same.
"""

import hashlib
import logging
import tempfile
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import delete, insert, select, text
from sqlalchemy.orm import Session

from app.config import Settings
from app.ingest.chunker import CodeChunk, chunk_file
from app.ingest.embedder import Embedder, EmbeddingError, iter_batches
from app.ingest.files import TooManyFilesError, iter_source_files
from app.ingest.git import CloneError, CloneResult
from app.models import Chunk, Repo, RepoStatus

log = logging.getLogger(__name__)

Cloner = Callable[[str, str | None, Path], CloneResult]
SessionFactory = Callable[[], Session]

# How the 0–100 progress bar is split between stages.
PROGRESS_CLONED = 10
PROGRESS_PARSED = 25

# Errors whose message is safe and useful to show in the dashboard.
USER_FACING_ERRORS = (CloneError, EmbeddingError, TooManyFilesError)

# A reused chunk gets the old row's vector without it ever travelling to Python and back.
_COPY_WITH_OLD_VECTOR = text(
    """
    INSERT INTO chunks (repo_id, commit_sha, path, language, kind, symbol,
                        start_line, end_line, content, embedding)
    SELECT :repo_id, :commit_sha, :path, :language, :kind, :symbol,
           :start_line, :end_line, :content, old.embedding
    FROM chunks AS old
    WHERE old.id = :old_id
    """
)


def index_repository(
    repo_id: int,
    *,
    session_factory: SessionFactory,
    embedder_factory: Callable[[], Embedder],
    clone: Cloner,
    settings: Settings,
) -> None:
    started = time.monotonic()
    with session_factory() as db:
        repo = db.get(Repo, repo_id)
        if repo is None:
            log.warning("Repo %s was deleted before indexing started", repo_id)
            return
        full_name, branch = repo.full_name, repo.default_branch
        previous_model = repo.embedding_model

    def update(**fields: object) -> None:
        with session_factory() as db:
            repo = db.get(Repo, repo_id)
            if repo is None:
                return
            for key, value in fields.items():
                setattr(repo, key, value)
            db.commit()

    update(
        status=RepoStatus.CLONING,
        progress=0,
        error=None,
        indexing_started_at=datetime.now(UTC),
    )
    try:
        embedder = embedder_factory()  # fail fast on a missing API key, before cloning
        with tempfile.TemporaryDirectory(prefix="devassist-") as tmp:
            checkout = Path(tmp) / "repo"
            cloned = clone(full_name, branch, checkout)
            update(
                status=RepoStatus.PARSING, progress=PROGRESS_CLONED, default_branch=cloned.branch
            )

            chunks: list[CodeChunk] = []
            file_count = 0
            for source in iter_source_files(
                checkout, max_file_bytes=settings.max_file_bytes, max_files=settings.max_files
            ):
                file_count += 1
                chunks.extend(chunk_file(source.path, source.language, source.text))
        log.info("%s: %d files, %d chunks", full_name, file_count, len(chunks))

        update(
            status=RepoStatus.EMBEDDING,
            progress=PROGRESS_PARSED,
            file_count=file_count,
            chunk_count=len(chunks),
        )
        stored, newest_old_id = _stored_chunks(session_factory, repo_id)
        if previous_model != embedder.model_name:
            stored = {}  # vectors from another model can't be compared with new ones
        texts = [_embedding_text(c.path, c.symbol, c.content) for c in chunks]
        reused = {i: stored[_key(t)] for i, t in enumerate(texts) if _key(t) in stored}
        to_embed = [i for i in range(len(chunks)) if i not in reused]
        log.info("%s: reusing %d of %d chunk vectors", full_name, len(reused), len(chunks))

        vectors: dict[int, list[float]] = {}
        tokens = 0
        new_texts = [texts[i] for i in to_embed]
        for start, batch in iter_batches(new_texts, embedder.batch_items, embedder.batch_chars):
            result = embedder.embed_documents(batch)
            for offset, vector in enumerate(result.vectors):
                vectors[to_embed[start + offset]] = vector
            tokens += result.tokens
            done = start + len(batch)
            update(
                # Capped at 99: 100 means "stored and searchable", which happens below.
                progress=min(
                    99, PROGRESS_PARSED + (100 - PROGRESS_PARSED) * done // len(new_texts)
                ),
                embedding_tokens=tokens,
            )

        def row(chunk: CodeChunk) -> dict[str, object]:
            return {
                "repo_id": repo_id,
                "commit_sha": cloned.sha,
                "path": chunk.path,
                "language": chunk.language,
                "kind": chunk.kind,
                "symbol": chunk.symbol,
                "start_line": chunk.start_line,  # updated even when the code only moved
                "end_line": chunk.end_line,
                "content": chunk.content,
            }

        with session_factory() as db:
            if vectors:
                db.execute(
                    insert(Chunk), [row(chunks[i]) | {"embedding": v} for i, v in vectors.items()]
                )
            if reused:
                db.execute(
                    _COPY_WITH_OLD_VECTOR,
                    [row(chunks[i]) | {"old_id": old_id} for i, old_id in reused.items()],
                )
            if newest_old_id is not None:
                # New rows get higher ids, so this removes exactly the previous index.
                db.execute(delete(Chunk).where(Chunk.repo_id == repo_id, Chunk.id <= newest_old_id))
            repo = db.get(Repo, repo_id)
            if repo is None:  # deleted while we were indexing; drop the work
                db.rollback()
                return
            repo.status = RepoStatus.READY
            repo.progress = 100
            repo.last_indexed_sha = cloned.sha
            repo.indexed_at = datetime.now(UTC)
            repo.embedding_tokens = tokens
            repo.embedding_model = embedder.model_name
            repo.chunks_reused = len(reused)
            db.commit()
        log.info("%s indexed in %.1fs", full_name, time.monotonic() - started)

    except Exception as exc:
        log.exception("Indexing %s failed", full_name)
        update(status=RepoStatus.FAILED, error=_user_message(exc))
        raise


def _stored_chunks(
    session_factory: SessionFactory, repo_id: int
) -> tuple[dict[str, int], int | None]:
    """The repo's stored chunk ids by the hash of their text, and the newest id."""
    by_key: dict[str, int] = {}
    newest: int | None = None
    with session_factory() as db:
        rows = db.execute(
            select(Chunk.id, Chunk.path, Chunk.symbol, Chunk.content).where(
                Chunk.repo_id == repo_id
            )
        )
        for chunk_id, path, symbol, content in rows:
            by_key.setdefault(_key(_embedding_text(path, symbol, content)), chunk_id)
            newest = chunk_id if newest is None else max(newest, chunk_id)
    return by_key, newest


def _key(embedding_text: str) -> str:
    return hashlib.sha256(embedding_text.encode()).hexdigest()


def _embedding_text(path: str, symbol: str | None, content: str) -> str:
    # The path and symbol carry meaning the code alone may not, e.g. "billing/retry.py".
    header = f"File: {path}"
    if symbol:
        header += f"\nSymbol: {symbol}"
    return f"{header}\n\n{content}"


def _user_message(exc: Exception) -> str:
    if isinstance(exc, USER_FACING_ERRORS):
        return str(exc)
    return "Indexing failed because of an internal error. Check the worker logs."
