"""TK-48 test-data flags on channels and recordings.

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "channels",
        sa.Column("is_test", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column(
        "recordings",
        sa.Column("is_test", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.execute("UPDATE recordings SET is_test = true WHERE source_path LIKE 'demo/%'")
    op.execute(
        "COMMENT ON COLUMN channels.is_test IS "
        "'測試／示範專用頻道，一鍵刪除時僅在已無任何錄音時刪除'"
    )
    op.execute(
        "COMMENT ON COLUMN recordings.is_test IS '測試／示範錄音，一鍵刪除時刪除'"
    )


def downgrade() -> None:
    op.drop_column("recordings", "is_test")
    op.drop_column("channels", "is_test")
