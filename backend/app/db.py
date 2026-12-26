"""PostgreSQL persistence with an explicit isolated SQLite test override."""
import os
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker, declarative_base
from sqlalchemy.pool import StaticPool

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql+psycopg2://localhost/reconguard")

# Isolated-test override: tests explicitly request SQLite via this env var
# rather than ever silently falling back to it in normal operation.
if os.environ.get("RECONLENS_TEST_SQLITE") == "1":
    DATABASE_URL = "sqlite:///:memory:"

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
# SQLite's :memory: creates a SEPARATE database per connection by default —
# a real bug caught while adding FastAPI TestClient coverage in Phase 6:
# the test fixture's create_all() and the API's own request-scoped session
# were silently hitting two different in-memory databases. StaticPool keeps
# every connection on one shared in-memory DB for the life of the engine,
# which is what an isolated-test SQLite setup actually needs.
engine_kwargs = {"connect_args": connect_args}
if DATABASE_URL.startswith("postgresql"):
    engine_kwargs.update(pool_size=3, max_overflow=0, pool_timeout=5, pool_pre_ping=True, pool_recycle=300)
if DATABASE_URL == "sqlite:///:memory:":
    engine_kwargs["poolclass"] = StaticPool
engine = create_engine(DATABASE_URL, **engine_kwargs)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def validate_production_database_url(value: str) -> None:
    url = make_url(value)
    if url.get_backend_name() != "postgresql" or not url.host:
        raise RuntimeError("Production requires a PostgreSQL database URL")
    if url.host not in ("localhost", "127.0.0.1", "::1"):
        if not url.username or not url.password or url.query.get("sslmode") not in ("require", "verify-ca", "verify-full"):
            raise RuntimeError("Remote production PostgreSQL requires credentials and TLS")


def init_db():
    """Create all tables. In production this should be superseded by Alembic
    migrations (scaffolded in backend/alembic/) — used directly here only to
    stand the schema up for this sandbox's demonstration and test runs."""
    from backend.app.security import production
    if production():
        if not os.environ.get("DATABASE_URL") or not DATABASE_URL.startswith("postgresql"):
            raise RuntimeError("Production requires a PostgreSQL DATABASE_URL")
        validate_production_database_url(DATABASE_URL)
        from alembic.config import Config
        from alembic.script import ScriptDirectory
        from alembic.runtime.migration import MigrationContext
        config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
        expected = ScriptDirectory.from_config(config).get_current_head()
        with engine.connect() as connection:
            current = MigrationContext.configure(connection).get_current_revision()
        if current != expected:
            raise RuntimeError("Database migrations must be applied before serving")
        return
    from backend.app.models import (  # noqa: F401 — import registers tables on Base
        batch, source_record, decision, evidence, review, exception as exc_model, audit,
    )
    from backend.app import demo_sessions  # noqa: F401
    Base.metadata.create_all(bind=engine)
