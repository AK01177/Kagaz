"""Align DB04 policy tables with the policy and RAG models.

Revision ID: d4e5f6a7b8c9
Revises: b7e2d4a1c905

The original policy migration created only the first version of the schema.
The application models also require policy metadata, text policy support,
nullable source documents for text policies, and embedding provenance.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "d4e5f6a7b8c9"
down_revision: Union[str, None] = "b7e2d4a1c905"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("policies", sa.Column("description", sa.String(), nullable=True))
    op.add_column(
        "policies",
        sa.Column("current_version", sa.String(length=50), nullable=False, server_default="v1"),
    )
    op.add_column("policies", sa.Column("content", sa.Text(), nullable=True))
    op.add_column(
        "policies",
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.add_column("policies", sa.Column("created_by", sa.String(length=36), nullable=True))
    op.add_column(
        "policies",
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.add_column("policy_versions", sa.Column("content", sa.Text(), nullable=True))
    op.add_column("policy_versions", sa.Column("changelog", sa.String(), nullable=True))
    op.add_column("policy_versions", sa.Column("created_by", sa.String(length=36), nullable=True))
    op.add_column(
        "policy_versions",
        sa.Column("embedding_model", sa.String(length=100), nullable=True),
    )
    with op.batch_alter_table("policy_versions") as batch:
        batch.alter_column(
            "source_document_id",
            existing_type=sa.String(length=36),
            nullable=True,
        )

    op.add_column("policy_chunks", sa.Column("content_hash", sa.String(length=64), nullable=True))
    op.create_index("ix_policy_chunks_content_hash", "policy_chunks", ["content_hash"])


def downgrade() -> None:
    op.drop_index("ix_policy_chunks_content_hash", table_name="policy_chunks")
    op.drop_column("policy_chunks", "content_hash")

    for column in ("embedding_model", "created_by", "changelog", "content"):
        op.drop_column("policy_versions", column)

    for column in (
        "updated_at",
        "created_by",
        "is_active",
        "content",
        "current_version",
        "description",
    ):
        op.drop_column("policies", column)
