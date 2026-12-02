import os

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

# Load backend/.env before reading DATABASE_URL. This module can be imported by
# the API, migration helpers, or the seed command, so don't rely on main.py
# having initialized the environment first.
load_dotenv()

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+psycopg2://postgres:postgres@localhost:5432/kagaz",
)

connect_args = {}
pool_options: dict = {"pool_pre_ping": True}
if "postgresql" in DATABASE_URL:
    connect_args["connect_timeout"] = 2
    # Opening a database connection is slow (seconds over a long distance), so keep a few
    # open and reuse them. Recycling before the pooler's idle timeout avoids stale ones.
    # DB_POOL_PRE_PING=false skips the extra "SELECT 1" round trip per request; only do
    # that once the API and the database are in the same region and connections stay healthy.
    pool_options.update(
        pool_pre_ping=os.getenv("DB_POOL_PRE_PING", "true").strip().lower() not in {"0", "false", "no"},
        pool_size=int(os.getenv("DB_POOL_SIZE", "5")),
        max_overflow=int(os.getenv("DB_MAX_OVERFLOW", "10")),
        pool_recycle=int(os.getenv("DB_POOL_RECYCLE_SECONDS", "300")),
    )

try:
    engine = create_engine(DATABASE_URL, connect_args=connect_args, **pool_options)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
except Exception:
    engine = None
    SessionLocal = None


def get_db():
    """FastAPI dependency — yields a DB session and closes it after the request."""
    if SessionLocal is None:
        yield None
        return

    try:
        db = SessionLocal()
    except Exception:
        yield None
        return

    try:
        db.execute(text("SELECT 1"))
    except Exception:
        try:
            db.close()
        except Exception:
            pass
        yield None
        return

    try:
        yield db
    finally:
        try:
            db.close()
        except Exception:
            pass
