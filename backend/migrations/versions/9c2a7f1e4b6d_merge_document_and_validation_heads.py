"""merge document metadata and validation migration heads

Revision ID: 9c2a7f1e4b6d
Revises: c7a3d9e1f452, e5f6a7b8c9d0
"""
from typing import Sequence, Union


revision: str = "9c2a7f1e4b6d"
down_revision: Union[str, Sequence[str], None] = (
    "c7a3d9e1f452",
    "e5f6a7b8c9d0",
)
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
