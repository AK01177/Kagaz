"""The PostgreSQL migration script must not create the same thing twice.

`alembic upgrade head --sql` succeeds even when it would fail on a real database, and the
SQLite migration test skips PostgreSQL-only statements, so the generated SQL is checked here.
"""
import re
from collections import Counter
from io import StringIO
from pathlib import Path

from alembic import command
from alembic.config import Config

BACKEND_DIR = Path(__file__).resolve().parents[1]
# "IF NOT EXISTS" statements are safe to repeat, so they are left out.
CREATING = re.compile(
    r"^\s*(CREATE TABLE (?!IF )\w+|ALTER TABLE \w+ ADD COLUMN \w+|CREATE (?:UNIQUE )?INDEX (?!IF )\w+|CREATE TYPE \w+)",
    re.MULTILINE,
)


def test_postgres_migrations_create_each_object_once(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg2://u:p@127.0.0.1:1/none")
    output = StringIO()
    config = Config(str(BACKEND_DIR / "alembic.ini"), output_buffer=output)
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    config.set_main_option("sqlalchemy.url", "postgresql+psycopg2://u:p@127.0.0.1:1/none")

    command.upgrade(config, "head", sql=True)

    created = Counter(CREATING.findall(output.getvalue()))
    assert created, "no statements were generated"
    assert [statement for statement, times in created.items() if times > 1] == []
