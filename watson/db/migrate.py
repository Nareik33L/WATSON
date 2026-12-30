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
        if "004_hubspot_stage_owner" not in applied:
            log.info("Applying migration 004_hubspot_stage_owner")
            _add_column(connection, "opportunity_snapshots", "stage_label", "TEXT DEFAULT ''")
            _add_column(connection, "opportunity_snapshots", "owner_id", "TEXT DEFAULT ''")
            _add_column(connection, "opportunity_snapshots", "owner_name", "TEXT DEFAULT ''")
            _add_column(connection, "opportunity_snapshots", "owner_status", "TEXT DEFAULT ''")
            _add_column(connection, "opportunity_snapshot_history", "stage_label", "TEXT DEFAULT ''")
            _add_column(connection, "opportunity_snapshot_history", "owner_id", "TEXT DEFAULT ''")
            _add_column(connection, "opportunity_snapshot_history", "owner_name", "TEXT DEFAULT ''")
            _add_column(connection, "opportunity_snapshot_history", "owner_status", "TEXT DEFAULT ''")
            _record(connection, "004_hubspot_stage_owner")
            log.info("Migration 004_hubspot_stage_owner applied")
        if "005_synthetic_isolation" not in applied:
            log.info("Applying migration 005_synthetic_isolation")
            Base.metadata.create_all(connection)
            _record(connection, "005_synthetic_isolation")
            log.info("Migration 005_synthetic_isolation applied")
        if "006_synthetic_excel_extract" not in applied:
            log.info("Applying migration 006_synthetic_excel_extract")
            Base.metadata.create_all(connection)
            _record(connection, "006_synthetic_excel_extract")
            log.info("Migration 006_synthetic_excel_extract applied")
        if "007_synthetic_matching" not in applied:
            log.info("Applying migration 007_synthetic_matching")
            Base.metadata.create_all(connection)
            _record(connection, "007_synthetic_matching")
            log.info("Migration 007_synthetic_matching applied")
        if "008_synthetic_discrepancy_evidence" not in applied:
            log.info("Applying migration 008_synthetic_discrepancy_evidence")
            Base.metadata.create_all(connection)
            _add_column(connection, "synthetic_discrepancies", "why_it_matters", "TEXT DEFAULT ''")
            _add_column(connection, "synthetic_discrepancies", "supporting_evidence", "TEXT DEFAULT ''")
            _record(connection, "008_synthetic_discrepancy_evidence")
            log.info("Migration 008_synthetic_discrepancy_evidence applied")
        if "009_synthetic_monitoring" not in applied:
            log.info("Applying migration 009_synthetic_monitoring")
            Base.metadata.create_all(connection)
            for column, definition in (
                ("identity_key", "TEXT DEFAULT ''"),
                ("category", "TEXT DEFAULT 'warning'"),
                ("opportunity_name", "TEXT DEFAULT ''"),
                ("what_happened", "TEXT DEFAULT ''"),
                ("why_it_matters", "TEXT DEFAULT ''"),
                ("evidence", "TEXT DEFAULT ''"),
                ("evidence_ids", "TEXT DEFAULT ''"),
                ("action", "TEXT DEFAULT ''"),
                ("consequence", "TEXT DEFAULT ''"),
                ("facts", "TEXT DEFAULT ''"),
                ("possible_explanations", "TEXT DEFAULT ''"),
                ("circumstances_hash", "TEXT DEFAULT ''"),
                ("surface", "INTEGER DEFAULT 1"),
                ("first_seen_date", "TEXT DEFAULT ''"),
                ("last_seen_date", "TEXT DEFAULT ''"),
                ("resolved_date", "TEXT DEFAULT ''"),
                ("data_origin", "TEXT DEFAULT 'synthetic'"),
                ("updated_at", "TEXT"),
            ):
                _add_column(connection, "monitor_findings", column, definition)
            _record(connection, "009_synthetic_monitoring")
            log.info("Migration 009_synthetic_monitoring applied")
        if "010_local_ai_cache" not in applied:
            log.info("Applying migration 010_local_ai_cache")
            Base.metadata.create_all(connection)
            _record(connection, "010_local_ai_cache")
            log.info("Migration 010_local_ai_cache applied")
        else:
            log.info("Migrations current at 010_local_ai_cache")


def _add_column(connection, table: str, column: str, definition: str) -> None:
    existing = {row[1] for row in connection.execute(text(f"PRAGMA table_info({table})"))}
    if column not in existing:
        connection.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {definition}"))


def _record(connection, version: str) -> None:
    connection.execute(
        text("INSERT INTO schema_migrations (version, applied_at) VALUES (:version, :applied_at)"),
        {"version": version, "applied_at": datetime.now(timezone.utc).isoformat()},
    )
