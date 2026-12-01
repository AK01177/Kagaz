"""Create DB05 validation result persistence.

Intentionally empty. Revision 6a4b9d2e7c31 already creates validation_results, so creating it
here again made `alembic upgrade head` fail. The revision stays so that history remains valid.

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
"""
from typing import Sequence, Union


revision: str = "e5f6a7b8c9d0"
down_revision: Union[str, None] = "d4e5f6a7b8c9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
