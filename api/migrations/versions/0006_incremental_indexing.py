"""reuse vectors of unchanged chunks when re-indexing

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Unknown for repos indexed before this, so their next re-index embeds everything once.
    op.add_column("repos", sa.Column("embedding_model", sa.String(200), nullable=True))
    op.add_column(
        "repos", sa.Column("chunks_reused", sa.Integer(), nullable=False, server_default="0")
    )


def downgrade() -> None:
    op.drop_column("repos", "chunks_reused")
    op.drop_column("repos", "embedding_model")
