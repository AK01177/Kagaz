"""Align DB04 policy tables with the policy and RAG models.

Intentionally empty. Revision b2d5e8f1a306 already adds these policy columns, so adding them
here again made `alembic upgrade head` fail. The revision stays so that history remains valid.

Revision ID: d4e5f6a7b8c9
Revises: b7e2d4a1c905
"""
from typing import Sequence, Union


revision: str = "d4e5f6a7b8c9"
down_revision: Union[str, None] = "b7e2d4a1c905"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
