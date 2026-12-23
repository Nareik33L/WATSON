"""Migration runner.

001 creates the demo fixture schema. 002 adds the context store beside that
fixture. Later phases add numbered steps recorded in schema_migrations.
"""

import logging
from datetime import datetime, timezone

from sqlalchemy import text
from sqlalchemy.engine import Engine

from watson.db.base import Base
from watson.db import models as _models  # noqa: F401

log = logging.getLogger("watson.db")


def migrate(engine: Engine) -> None:
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version TEXT PRIMARY KEY,
                    applied_at TEXT NOT NULL
                )
                """
            )
        )
        applied = {row[0] for row in connection.execute(text("SELECT version FROM schema_migrations"))}
        if "001_initial" not in applied:
            log.info("Applying migration 001_initial")
            Base.metadata.create_all(connection)
            _record(connection, "001_initial")
            log.info("Migration 001_initial applied")
        if "002_context_store" not in applied:
            log.info("Applying migration 002_context_store")
            Base.metadata.create_all(connection)
            _record(connection, "002_context_store")
            log.info("Migration 002_context_store applied")
        if "003_recommendation_decisions" not in applied:
            log.info("Applying migration 003_recommendation_decisions")
            Base.metadata.create_all(connection)
            _record(connection, "003_recommendation_decisions")
            log.info("Migration 003_recommendation_decisions applied")
        else:
            log.info("Migrations current at 003_recommendation_decisions")


def _record(connection, version: str) -> None:
    connection.execute(
        text("INSERT INTO schema_migrations (version, applied_at) VALUES (:version, :applied_at)"),
        {"version": version, "applied_at": datetime.now(timezone.utc).isoformat()},
    )
