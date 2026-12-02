"""create organization invites

Revision ID: d8e2f7a1c904
Revises: f2b8c4d1e9a3
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "d8e2f7a1c904"
down_revision: Union[str, Sequence[str], None] = "f2b8c4d1e9a3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    roles = ("SUBMITTER", "REVIEWER", "APPROVER", "ORG_ADMIN", "SYSTEM_ADMIN", "COMPLIANCE", "AUDITOR")
    # The membershiprole type already exists (created with the memberships table), so on
    # PostgreSQL reuse it instead of trying to CREATE TYPE again.
    membership_role = sa.Enum(*roles, name="membershiprole").with_variant(
        postgresql.ENUM(*roles, name="membershiprole", create_type=False), "postgresql"
    )
    op.create_table(
        "organization_invites",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("organization_id", sa.String(length=36), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("role", membership_role, nullable=False),
        sa.Column("created_by", sa.String(length=36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("max_uses", sa.Integer(), nullable=True),
        sa.Column("uses_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("is_revoked", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("code", name="uq_organization_invites_code"),
    )
    op.create_index("ix_organization_invites_organization_id", "organization_invites", ["organization_id"])
    op.create_index("ix_organization_invites_code", "organization_invites", ["code"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_organization_invites_code", table_name="organization_invites")
    op.drop_index("ix_organization_invites_organization_id", table_name="organization_invites")
    op.drop_table("organization_invites")
