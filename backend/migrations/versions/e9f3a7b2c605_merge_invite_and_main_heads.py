"""merge invite and main migration heads

Revision ID: e9f3a7b2c605
Revises: 9c2a7f1e4b6d, d8e2f7a1c904
"""
from typing import Sequence, Union


revision: str = "e9f3a7b2c605"
down_revision: Union[str, Sequence[str], None] = (
    "9c2a7f1e4b6d",
    "d8e2f7a1c904",
)
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
