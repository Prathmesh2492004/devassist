from datetime import timedelta
from functools import lru_cache
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

Effort = Literal["low", "medium", "high"]


class Settings(BaseSettings):
    """App settings, read from environment variables or a .env file."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "DevAssist API"
    environment: str = "development"
    database_url: str = "postgresql+psycopg://devassist:devassist@localhost:5432/devassist"
    redis_url: str = "redis://localhost:6379/0"
    cors_origins: list[str] = ["http://localhost:3000"]

    # Embeddings. "ollama" runs a local model (free, no limits); "voyage" uses the Voyage AI API.
    embedding_provider: Literal["ollama", "voyage"] = "ollama"
    ollama_url: str = "http://localhost:11434"
    # Must output 1024-dimensional vectors to match the chunks.embedding column.
    ollama_model: str = "qwen3-embedding:0.6b"
    voyage_api_key: SecretStr | None = None
    voyage_model: str = "voyage-code-3"

    # Answers. "ollama" runs a local model (free, private, weaker); "anthropic" uses Claude
    # (better answers, about $0.02 per question with Sonnet, needs a key with credits).
    answer_provider: Literal["ollama", "anthropic"] = "ollama"
    ollama_answer_model: str = "qwen2.5-coder:3b"
    # Tokens the local model can read at once. Must hold the system prompt, the excerpts, the
    # recent conversation and the answer. 8K fits a 3B model fully on a 4 GB GPU.
    ollama_answer_context: int = 8_192
    anthropic_api_key: SecretStr | None = None
    claude_answer_model: str = "claude-sonnet-5-5"
    # How much Claude thinks before answering. "low" keeps answers fast; raise it for harder
    # questions about how a whole system fits together.
    claude_answer_effort: Effort = "low"
    # How much code goes to the model with each question: at most this many chunks, and at
    # most this many characters of code in total (the best-ranked chunks are kept).
    answer_sources: int = 6
    answer_source_chars: int = 16_000

    # Pull request reviews. Public PRs need no token, but GitHub allows only 60 anonymous API
    # requests an hour; a free personal access token (no scopes) raises that to 5,000.
    github_token: SecretStr | None = None
    review_max_files: int = 15
    review_max_findings_per_file: int = 3

    # The GitHub App that reviews new pull requests and comments on them. The setup page at
    # /github-app/setup creates the app and saves its ID, key and secret to github_app_file;
    # the three variables below are for an app made by hand instead.
    github_app_id: str | None = None
    github_app_private_key_path: str | None = None
    github_webhook_secret: SecretStr | None = None
    github_app_file: str = ".secrets/github-app.json"
    # Where GitHub sends events. GitHub can't reach localhost, so locally a Cloudflare quick
    # tunnel gives the API a public address; its metrics port reports what that address is.
    # On a server with a fixed address, set GITHUB_WEBHOOK_URL to .../webhooks/github instead.
    github_webhook_url: str | None = None
    tunnel_metrics_url: str | None = None
    # This API's address as your browser sees it, for GitHub to send you back after setup.
    public_api_url: str = "http://localhost:8000"
    # The app's homepage on GitHub's app page.
    github_app_homepage: str = "https://github.com/Prathmesh2492004/devassist"

    # Sign in with GitHub. Off until both are set: then DevAssist acts as one local user.
    # They come from the GitHub App's settings page (its "Client ID" and a client secret).
    github_client_id: str | None = None
    github_client_secret: SecretStr | None = None
    # Signs session cookies. If unset, a random key is generated once and saved next to
    # github_app_file. Changing it signs everyone out.
    session_secret: SecretStr | None = None
    session_lifetime: timedelta = timedelta(days=14)
    # Where the web app runs, to send people back after signing in.
    web_url: str = "http://localhost:3000"

    # Per-user limits an hour on the slow actions (0 turns one off). A local 3B model
    # answers in 5-20 s, so 60 questions is about 10 minutes of its time.
    questions_per_hour: int = 60
    reviews_per_hour: int = 20
    repos_per_hour: int = 10  # adding or re-indexing a repository

    # Indexing limits: keep one huge or unusual repo from exhausting the worker.
    clone_timeout_seconds: int = 300
    max_file_bytes: int = 300_000
    max_files: int = 10_000


@lru_cache
def get_settings() -> Settings:
    return Settings()
