"""issued_credentials

Revision ID: 66bc6ff90236
Revises: b6160aea17cf
Create Date: 2026-05-04 13:00:00.000000+00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "66bc6ff90236"
down_revision: Union[str, None] = "b6160aea17cf"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "issued_credentials",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("trust_score_id", sa.UUID(), nullable=True),
        sa.Column("issuer_did", sa.String(length=256), nullable=False),
        sa.Column("holder_did", sa.String(length=256), nullable=False),
        sa.Column("jwt", sa.Text(), nullable=False),
        sa.Column(
            "vc_payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False
        ),
        sa.Column(
            "issued_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["trust_score_id"], ["trust_scores.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_issued_credentials_user_id"),
        "issued_credentials",
        ["user_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_issued_credentials_holder_did"),
        "issued_credentials",
        ["holder_did"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_issued_credentials_holder_did"),
        table_name="issued_credentials",
    )
    op.drop_index(
        op.f("ix_issued_credentials_user_id"),
        table_name="issued_credentials",
    )
    op.drop_table("issued_credentials")
