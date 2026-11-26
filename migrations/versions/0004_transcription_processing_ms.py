"""TK-57 transcription processing time.

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "transcriptions",
        sa.Column("processing_ms", sa.Integer(), nullable=True),
    )
    op.execute(
        "COMMENT ON COLUMN transcriptions.processing_ms IS "
        "'最近一次轉錄實際耗時（毫秒，不含排隊）'"
    )


def downgrade() -> None:
    op.drop_column("transcriptions", "processing_ms")
