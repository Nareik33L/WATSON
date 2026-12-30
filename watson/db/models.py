"""Core tables.

Phase 1 stores a simplified form of the entities later phases need: user,
organisation, customer (the company account), contact, opportunity, interaction,
commitment, approval, and source reference, plus the thin service tables
(integration, sync, audit, file, intelligence).

Every business row carries organisation_id so a later tenant split does not
require a new shape. data_origin is 'demo' for the Helios fixture, 'live' for
gated HubSpot context, and 'synthetic' for the fictional synthetic organisation.
Context-store tables sit beside that fixture and are not filled with demo CRM
copies.
"""

from datetime import date, datetime

from sqlalchemy import JSON, Date, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from watson.db.base import Base


class Organisation(Base):
    __tablename__ = "organisations"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    data_origin: Mapped[str] = mapped_column(String(16), default="demo")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organisation_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(64))
    region: Mapped[str] = mapped_column(String(64), default="")
    data_origin: Mapped[str] = mapped_column(String(16), default="demo")


class Customer(Base):
    """Company account. A separate company table can be split out later."""

    __tablename__ = "customers"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organisation_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    industry: Mapped[str] = mapped_column(String(120))
    region: Mapped[str] = mapped_column(String(64))
    business_unit: Mapped[str] = mapped_column(String(64))
    importance: Mapped[str] = mapped_column(String(32))
    summary: Mapped[str] = mapped_column(Text, default="")
    data_origin: Mapped[str] = mapped_column(String(16), default="demo")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (Index("ix_customer_region", "organisation_id", "region"),)


class Contact(Base):
    __tablename__ = "contacts"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organisation_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    title: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(200))
    phone: Mapped[str] = mapped_column(String(64), default="")
    active: Mapped[bool] = mapped_column(default=True)
    note: Mapped[str] = mapped_column(Text, default="")
    data_origin: Mapped[str] = mapped_column(String(16), default="demo")


class Opportunity(Base):
    __tablename__ = "opportunities"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organisation_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.id"), index=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(240))
    product: Mapped[str] = mapped_column(String(120))
    pipeline: Mapped[str] = mapped_column(String(64))
    stage: Mapped[str] = mapped_column(String(64))
    value: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(8), default="GBP")
    crm_probability: Mapped[int] = mapped_column(Integer)
    forecast_category: Mapped[str] = mapped_column(String(64))
    close_date: Mapped[date] = mapped_column(Date)
    previous_close_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    previous_stage: Mapped[str | None] = mapped_column(String(64), nullable=True)
    health: Mapped[str] = mapped_column(String(32))
    momentum: Mapped[str] = mapped_column(String(32))
    next_step: Mapped[str] = mapped_column(Text, default="")
    situation: Mapped[str] = mapped_column(Text, default="")
    last_interaction_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    next_interaction_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    simulated_probability: Mapped[int | None] = mapped_column(Integer, nullable=True)
    simulated_confidence: Mapped[str | None] = mapped_column(String(32), nullable=True)
    simulated_assumption: Mapped[str | None] = mapped_column(Text, nullable=True)
    data_origin: Mapped[str] = mapped_column(String(16), default="demo")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (Index("ix_opp_stage", "organisation_id", "stage"),)


class OpportunityContact(Base):
    __tablename__ = "opportunity_contacts"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organisation_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True)
    opportunity_id: Mapped[str] = mapped_column(ForeignKey("opportunities.id"), index=True)
    contact_id: Mapped[str] = mapped_column(ForeignKey("contacts.id"), index=True)
    role: Mapped[str] = mapped_column(String(64))
    is_primary: Mapped[bool] = mapped_column(default=False)


class SourceReference(Base):
    __tablename__ = "source_references"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organisation_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True)
    customer_id: Mapped[str | None] = mapped_column(ForeignKey("customers.id"), nullable=True, index=True)
    opportunity_id: Mapped[str | None] = mapped_column(ForeignKey("opportunities.id"), nullable=True)
    source_system: Mapped[str] = mapped_column(String(32))
    external_id: Mapped[str] = mapped_column(String(120))
    label: Mapped[str] = mapped_column(String(200))
    occurred_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    summary: Mapped[str] = mapped_column(Text, default="")
    data_origin: Mapped[str] = mapped_column(String(16), default="demo")


class Interaction(Base):
    __tablename__ = "interactions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organisation_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.id"), index=True)
    opportunity_id: Mapped[str | None] = mapped_column(ForeignKey("opportunities.id"), nullable=True, index=True)
    source_reference_id: Mapped[str | None] = mapped_column(ForeignKey("source_references.id"), nullable=True)
    type: Mapped[str] = mapped_column(String(32))
    direction: Mapped[str | None] = mapped_column(String(32), nullable=True)
    title: Mapped[str] = mapped_column(String(240))
    summary: Mapped[str] = mapped_column(Text, default="")
    detail: Mapped[str] = mapped_column(Text, default="")
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    participants: Mapped[list] = mapped_column(JSON, default=list)
    data_origin: Mapped[str] = mapped_column(String(16), default="demo")


class Commitment(Base):
    __tablename__ = "commitments"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organisation_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.id"), index=True)
    opportunity_id: Mapped[str | None] = mapped_column(ForeignKey("opportunities.id"), nullable=True, index=True)
    source_reference_id: Mapped[str | None] = mapped_column(ForeignKey("source_references.id"), nullable=True)
    owner_name: Mapped[str] = mapped_column(String(200))
    owner_side: Mapped[str] = mapped_column(String(32))
    description: Mapped[str] = mapped_column(Text)
    importance: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(32))
    due_date: Mapped[date] = mapped_column(Date)
    evidence: Mapped[str] = mapped_column(Text, default="")
    related_recommendation: Mapped[str] = mapped_column(Text, default="")
    completion_note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    data_origin: Mapped[str] = mapped_column(String(16), default="demo")


class Approval(Base):
    __tablename__ = "approvals"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organisation_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True)
    customer_id: Mapped[str | None] = mapped_column(ForeignKey("customers.id"), nullable=True, index=True)
    opportunity_id: Mapped[str | None] = mapped_column(ForeignKey("opportunities.id"), nullable=True, index=True)
    source_reference_id: Mapped[str | None] = mapped_column(ForeignKey("source_references.id"), nullable=True)
    action_type: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(240))
    proposed_action: Mapped[str] = mapped_column(Text)
    source_system: Mapped[str] = mapped_column(String(32))
    current_value: Mapped[str] = mapped_column(Text, default="")
    proposed_value: Mapped[str] = mapped_column(Text, default="")
    reason: Mapped[str] = mapped_column(Text, default="")
    evidence: Mapped[str] = mapped_column(Text, default="")
    impact: Mapped[str] = mapped_column(Text, default="")
    constraint_note: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(32), default="pending")
    revision: Mapped[int] = mapped_column(Integer, default=1)
    decision_note: Mapped[str] = mapped_column(Text, default="")
    decided_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    data_origin: Mapped[str] = mapped_column(String(16), default="demo")


class IntelligenceRecord(Base):
    __tablename__ = "intelligence_records"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organisation_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True)
    customer_id: Mapped[str | None] = mapped_column(ForeignKey("customers.id"), nullable=True, index=True)
    opportunity_id: Mapped[str | None] = mapped_column(ForeignKey("opportunities.id"), nullable=True, index=True)
    source_reference_id: Mapped[str | None] = mapped_column(ForeignKey("source_references.id"), nullable=True)
    category: Mapped[str] = mapped_column(String(64))
    summary: Mapped[str] = mapped_column(Text)
    producer: Mapped[str] = mapped_column(String(32), default="demo_record")
    data_origin: Mapped[str] = mapped_column(String(16), default="demo")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class PortfolioChange(Base):
    __tablename__ = "portfolio_changes"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organisation_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True)
    customer_id: Mapped[str | None] = mapped_column(ForeignKey("customers.id"), nullable=True)
    opportunity_id: Mapped[str | None] = mapped_column(ForeignKey("opportunities.id"), nullable=True)
    source_system: Mapped[str] = mapped_column(String(32))
    kind: Mapped[str] = mapped_column(String(64))
    summary: Mapped[str] = mapped_column(Text)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    data_origin: Mapped[str] = mapped_column(String(16), default="demo")


class Integration(Base):
    __tablename__ = "integrations"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organisation_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True)
    key: Mapped[str] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(120))
    summary: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(32), default="simulated")
    mode: Mapped[str] = mapped_column(String(32), default="simulated")
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    records_seen: Mapped[int] = mapped_column(Integer, default=0)
    data_origin: Mapped[str] = mapped_column(String(16), default="demo")

    __table_args__ = (UniqueConstraint("organisation_id", "key", name="uq_integration_key"),)


class IntegrationConfig(Base):
    __tablename__ = "integration_configs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organisation_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True)
    integration_id: Mapped[str] = mapped_column(ForeignKey("integrations.id"), index=True)
    poll_interval_minutes: Mapped[int] = mapped_column(Integer, default=15)
    enabled: Mapped[bool] = mapped_column(default=False)
    notes: Mapped[str] = mapped_column(Text, default="")


class SyncJob(Base):
    __tablename__ = "sync_jobs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organisation_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True)
    integration_id: Mapped[str] = mapped_column(ForeignKey("integrations.id"), index=True)
    status: Mapped[str] = mapped_column(String(32))
    trigger: Mapped[str] = mapped_column(String(32))
    records_processed: Mapped[int] = mapped_column(Integer, default=0)
    message: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SyncEvent(Base):
    __tablename__ = "sync_events"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organisation_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True)
    integration_id: Mapped[str] = mapped_column(ForeignKey("integrations.id"), index=True)
    sync_job_id: Mapped[str] = mapped_column(ForeignKey("sync_jobs.id"), index=True)
    event_type: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(32))
    message: Mapped[str] = mapped_column(Text, default="")
    dedup_key: Mapped[str] = mapped_column(String(160), default="")
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AuditRecord(Base):
    __tablename__ = "audit_records"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organisation_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True)
    actor_user_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    actor: Mapped[str] = mapped_column(String(200))
    action: Mapped[str] = mapped_column(String(64))
    entity_type: Mapped[str] = mapped_column(String(64))
    entity_id: Mapped[str] = mapped_column(String(64))
    detail: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class StoredFile(Base):
    __tablename__ = "files"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organisation_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True)
    name: Mapped[str] = mapped_column(String(240))
    kind: Mapped[str] = mapped_column(String(32))
    row_count: Mapped[int] = mapped_column(Integer, default=0)
    issue_count: Mapped[int] = mapped_column(Integer, default=0)
    summary: Mapped[str] = mapped_column(Text, default="")
    findings: Mapped[list] = mapped_column(JSON, default=list)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    data_origin: Mapped[str] = mapped_column(String(16), default="demo")


class Setting(Base):
    __tablename__ = "settings"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organisation_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True)
    key: Mapped[str] = mapped_column(String(120))
    value: Mapped[str] = mapped_column(Text, default="")

    __table_args__ = (UniqueConstraint("organisation_id", "key", name="uq_setting_org_key"),)


class ContextSource(Base):
    """Live source registry. Phase 1 records disconnected sources only."""

    __tablename__ = "context_sources"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organisation_id: Mapped[str] = mapped_column(String(64), index=True)
    key: Mapped[str] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(32), default="disconnected")
    last_error: Mapped[str] = mapped_column(Text, default="")
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    records_processed: Mapped[int] = mapped_column(Integer, default=0)

    __table_args__ = (UniqueConstraint("organisation_id", "key", name="uq_context_source_key"),)


class SourceCheckpoint(Base):
    __tablename__ = "source_checkpoints"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organisation_id: Mapped[str] = mapped_column(String(64), index=True)
    source_key: Mapped[str] = mapped_column(String(32))
    cursor: Mapped[str] = mapped_column(String(240), default="")
    watermark: Mapped[str] = mapped_column(String(64), default="")
    last_batch_id: Mapped[str] = mapped_column(String(64), default="")
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (UniqueConstraint("organisation_id", "source_key", name="uq_source_checkpoint"),)


class SyncRun(Base):
    __tablename__ = "context_sync_runs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organisation_id: Mapped[str] = mapped_column(String(64), index=True)
    source_key: Mapped[str] = mapped_column(String(32), index=True)
    trigger: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(32))
    message: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SyncBatch(Base):
    __tablename__ = "context_sync_batches"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organisation_id: Mapped[str] = mapped_column(String(64), index=True)
    run_id: Mapped[str] = mapped_column(String(64), index=True)
    source_key: Mapped[str] = mapped_column(String(32), index=True)
    status: Mapped[str] = mapped_column(String(32))
    events_committed: Mapped[int] = mapped_column(Integer, default=0)
    checkpoint_after: Mapped[str] = mapped_column(String(240), default="")
    message: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SourceRef(Base):
    __tablename__ = "context_source_refs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organisation_id: Mapped[str] = mapped_column(String(64), index=True)
    source_system: Mapped[str] = mapped_column(String(32))
    object_type: Mapped[str] = mapped_column(String(32))
    external_id: Mapped[str] = mapped_column(String(120))
    label: Mapped[str] = mapped_column(String(200), default="")
    deep_link: Mapped[str] = mapped_column(String(400), default="")
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "organisation_id",
            "source_system",
            "object_type",
            "external_id",
            name="uq_context_source_ref",
        ),
    )


class OpportunitySnapshot(Base):
    __tablename__ = "opportunity_snapshots"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organisation_id: Mapped[str] = mapped_column(String(64), index=True)
    source_system: Mapped[str] = mapped_column(String(32))
    source_opportunity_id: Mapped[str] = mapped_column(String(120))
    customer_ref: Mapped[str] = mapped_column(String(120), default="")
    display_name: Mapped[str] = mapped_column(String(240), default="")
    stage: Mapped[str] = mapped_column(String(64), default="")
    stage_label: Mapped[str] = mapped_column(String(120), default="")
    owner_id: Mapped[str] = mapped_column(String(64), default="")
    owner_name: Mapped[str] = mapped_column(String(200), default="")
    owner_status: Mapped[str] = mapped_column(String(32), default="")
    value: Mapped[str] = mapped_column(String(40), default="")
    currency: Mapped[str] = mapped_column(String(8), default="")
    close_date: Mapped[str] = mapped_column(String(32), default="")
    last_customer_engagement_at: Mapped[str] = mapped_column(String(64), default="")
    last_internal_activity_at: Mapped[str] = mapped_column(String(64), default="")
    last_progression_at: Mapped[str] = mapped_column(String(64), default="")
    last_record_update_at: Mapped[str] = mapped_column(String(64), default="")
    outstanding_action_status: Mapped[str] = mapped_column(String(64), default="")
    coverage: Mapped[str] = mapped_column(String(32), default="incomplete")
    summary: Mapped[str] = mapped_column(Text, default="")
    content_hash: Mapped[str] = mapped_column(String(64), default="")
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "organisation_id",
            "source_system",
            "source_opportunity_id",
            name="uq_opportunity_snapshot",
        ),
    )


class OpportunitySnapshotHistory(Base):
    __tablename__ = "opportunity_snapshot_history"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organisation_id: Mapped[str] = mapped_column(String(64), index=True)
    snapshot_id: Mapped[str] = mapped_column(String(64), index=True)
    source_system: Mapped[str] = mapped_column(String(32))
    source_opportunity_id: Mapped[str] = mapped_column(String(120))
    stage: Mapped[str] = mapped_column(String(64), default="")
    stage_label: Mapped[str] = mapped_column(String(120), default="")
    owner_id: Mapped[str] = mapped_column(String(64), default="")
    owner_name: Mapped[str] = mapped_column(String(200), default="")
    owner_status: Mapped[str] = mapped_column(String(32), default="")
    value: Mapped[str] = mapped_column(String(40), default="")
    close_date: Mapped[str] = mapped_column(String(32), default="")
    last_customer_engagement_at: Mapped[str] = mapped_column(String(64), default="")
    last_internal_activity_at: Mapped[str] = mapped_column(String(64), default="")
    last_progression_at: Mapped[str] = mapped_column(String(64), default="")
    last_record_update_at: Mapped[str] = mapped_column(String(64), default="")
    outstanding_action_status: Mapped[str] = mapped_column(String(64), default="")
    coverage: Mapped[str] = mapped_column(String(32), default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    content_hash: Mapped[str] = mapped_column(String(64), default="")
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    trigger_event_id: Mapped[str] = mapped_column(String(64), default="")


class CustomerContext(Base):
    __tablename__ = "customer_contexts"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organisation_id: Mapped[str] = mapped_column(String(64), index=True)
    source_system: Mapped[str] = mapped_column(String(32))
    source_customer_id: Mapped[str] = mapped_column(String(120))
    display_name: Mapped[str] = mapped_column(String(200), default="")
    relationship_summary: Mapped[str] = mapped_column(Text, default="")
    coverage: Mapped[str] = mapped_column(String(32), default="incomplete")
    content_hash: Mapped[str] = mapped_column(String(64), default="")
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "organisation_id",
            "source_system",
            "source_customer_id",
            name="uq_customer_context",
        ),
    )


class CustomerContextHistory(Base):
    __tablename__ = "customer_context_history"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organisation_id: Mapped[str] = mapped_column(String(64), index=True)
    context_id: Mapped[str] = mapped_column(String(64), index=True)
    relationship_summary: Mapped[str] = mapped_column(Text, default="")
    coverage: Mapped[str] = mapped_column(String(32), default="")
    content_hash: Mapped[str] = mapped_column(String(64), default="")
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ActivityContext(Base):
    __tablename__ = "activity_contexts"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organisation_id: Mapped[str] = mapped_column(String(64), index=True)
    source_system: Mapped[str] = mapped_column(String(32))
    source_event_id: Mapped[str] = mapped_column(String(120))
    occurred_at: Mapped[str] = mapped_column(String(64), default="")
    event_type: Mapped[str] = mapped_column(String(64), default="")
    measure: Mapped[str] = mapped_column(String(32), default="record_update")
    customer_ref: Mapped[str] = mapped_column(String(120), default="")
    opportunity_ref: Mapped[str] = mapped_column(String(120), default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    source_reference: Mapped[str] = mapped_column(String(240), default="")
    processing_status: Mapped[str] = mapped_column(String(32), default="processed")
    dedup_key: Mapped[str] = mapped_column(String(240), default="")

    __table_args__ = (UniqueConstraint("organisation_id", "dedup_key", name="uq_activity_dedup"),)


class OpportunityLink(Base):
    __tablename__ = "opportunity_links"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organisation_id: Mapped[str] = mapped_column(String(64), index=True)
    hubspot_ref: Mapped[str] = mapped_column(String(120), default="")
    excel_ref: Mapped[str] = mapped_column(String(120), default="")
    match_state: Mapped[str] = mapped_column(String(32), default="unmatched")
    rule_id: Mapped[str] = mapped_column(String(64), default="")
    evidence: Mapped[str] = mapped_column(Text, default="")
    decided_by: Mapped[str] = mapped_column(String(200), default="")
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class MonitorFinding(Base):
    __tablename__ = "monitor_findings"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organisation_id: Mapped[str] = mapped_column(String(64), index=True)
    opportunity_ref: Mapped[str] = mapped_column(String(120), default="")
    kind: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(32), default="unknown")
    summary: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    identity_key: Mapped[str] = mapped_column(String(500), default="", index=True)
    category: Mapped[str] = mapped_column(String(32), default="warning")
    opportunity_name: Mapped[str] = mapped_column(String(240), default="")
    what_happened: Mapped[str] = mapped_column(Text, default="")
    why_it_matters: Mapped[str] = mapped_column(Text, default="")
    evidence: Mapped[str] = mapped_column(Text, default="")
    evidence_ids: Mapped[str] = mapped_column(Text, default="")
    action: Mapped[str] = mapped_column(Text, default="")
    consequence: Mapped[str] = mapped_column(Text, default="")
    facts: Mapped[str] = mapped_column(Text, default="")
    possible_explanations: Mapped[str] = mapped_column(Text, default="")
    circumstances_hash: Mapped[str] = mapped_column(String(64), default="")
    surface: Mapped[bool] = mapped_column(default=True)
    first_seen_date: Mapped[str] = mapped_column(String(32), default="")
    last_seen_date: Mapped[str] = mapped_column(String(32), default="")
    resolved_date: Mapped[str] = mapped_column(String(32), default="")
    data_origin: Mapped[str] = mapped_column(String(16), default="synthetic")
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class HubSpotActivityCoverage(Base):
    __tablename__ = "hubspot_activity_coverage"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organisation_id: Mapped[str] = mapped_column(String(64), index=True)
    activity_type: Mapped[str] = mapped_column(String(32))
    available: Mapped[bool] = mapped_column(default=False)
    monitored: Mapped[bool] = mapped_column(default=False)
    unavailable_reason: Mapped[str] = mapped_column(String(120), default="disconnected")
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("organisation_id", "activity_type", name="uq_hubspot_activity_coverage"),
    )


class Recommendation(Base):
    __tablename__ = "recommendations"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organisation_id: Mapped[str] = mapped_column(String(64), index=True)
    opportunity_ref: Mapped[str] = mapped_column(String(120), default="")
    customer_ref: Mapped[str] = mapped_column(String(120), default="")
    kind: Mapped[str] = mapped_column(String(64), default="recommendation")
    original_text: Mapped[str] = mapped_column(Text, default="")
    current_text: Mapped[str] = mapped_column(Text, default="")
    identity_key: Mapped[str] = mapped_column(String(400), index=True)
    action_key: Mapped[str] = mapped_column(String(120), default="")
    basis_key: Mapped[str] = mapped_column(String(120), default="")
    evidence_ids: Mapped[str] = mapped_column(Text, default="")
    circumstances: Mapped[str] = mapped_column(Text, default="")
    circumstances_hash: Mapped[str] = mapped_column(String(64), default="")
    status: Mapped[str] = mapped_column(String(32), default="open")
    data_origin: Mapped[str] = mapped_column(String(16), default="live")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class RecommendationDecision(Base):
    __tablename__ = "recommendation_decisions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organisation_id: Mapped[str] = mapped_column(String(64), index=True)
    recommendation_id: Mapped[str] = mapped_column(String(64), index=True)
    identity_key: Mapped[str] = mapped_column(String(400), index=True)
    decision: Mapped[str] = mapped_column(String(32))
    decision_scope: Mapped[str] = mapped_column(String(32), default="individual")
    reason: Mapped[str] = mapped_column(Text, default="")
    original_text: Mapped[str] = mapped_column(Text, default="")
    edited_text: Mapped[str] = mapped_column(Text, default="")
    evidence_ids: Mapped[str] = mapped_column(Text, default="")
    circumstances: Mapped[str] = mapped_column(Text, default="")
    circumstances_hash: Mapped[str] = mapped_column(String(64), default="")
    decided_by: Mapped[str] = mapped_column(String(200), default="")
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    reconsider_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    local_only: Mapped[bool] = mapped_column(default=True)


class SyntheticExcelExtract(Base):
    """Mapped synthetic Excel row. The raw workbook is not dashboard data."""

    __tablename__ = "synthetic_excel_extracts"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organisation_id: Mapped[str] = mapped_column(String(64), index=True)
    source_system: Mapped[str] = mapped_column(String(32), default="synthetic_excel")
    excel_opportunity_id: Mapped[str] = mapped_column(String(120))
    hubspot_deal_id: Mapped[str] = mapped_column(String(120), default="")
    company_name: Mapped[str] = mapped_column(String(200), default="")
    opportunity_name: Mapped[str] = mapped_column(String(240), default="")
    deal_value: Mapped[str] = mapped_column(String(40), default="")
    currency: Mapped[str] = mapped_column(String(16), default="")
    owner: Mapped[str] = mapped_column(String(200), default="")
    stage: Mapped[str] = mapped_column(String(64), default="")
    probability: Mapped[str] = mapped_column(String(32), default="")
    close_date: Mapped[str] = mapped_column(String(32), default="")
    forecast_category: Mapped[str] = mapped_column(String(64), default="")
    last_contact_date: Mapped[str] = mapped_column(String(32), default="")
    next_step: Mapped[str] = mapped_column(Text, default="")
    follow_up_date: Mapped[str] = mapped_column(String(32), default="")
    commercial_notes: Mapped[str] = mapped_column(Text, default="")
    source_row_ref: Mapped[str] = mapped_column(String(64), default="")
    validation_status: Mapped[str] = mapped_column(String(32), default="")
    validation_warnings: Mapped[str] = mapped_column(Text, default="")
    workbook_version: Mapped[str] = mapped_column(String(64), default="")
    content_hash: Mapped[str] = mapped_column(String(64), default="")
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "organisation_id",
            "excel_opportunity_id",
            name="uq_synthetic_excel_extract",
        ),
    )


class SyntheticDiscrepancy(Base):
    """One HubSpot/Excel difference. Neither source is marked correct."""

    __tablename__ = "synthetic_discrepancies"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organisation_id: Mapped[str] = mapped_column(String(64), index=True)
    identity_key: Mapped[str] = mapped_column(String(400), index=True)
    hubspot_ref: Mapped[str] = mapped_column(String(120), default="")
    excel_ref: Mapped[str] = mapped_column(String(120), default="")
    field_name: Mapped[str] = mapped_column(String(64), default="")
    hubspot_value: Mapped[str] = mapped_column(Text, default="")
    excel_value: Mapped[str] = mapped_column(Text, default="")
    explanation: Mapped[str] = mapped_column(Text, default="")
    why_it_matters: Mapped[str] = mapped_column(Text, default="")
    review_action: Mapped[str] = mapped_column(Text, default="")
    evidence_ids: Mapped[str] = mapped_column(Text, default="")
    supporting_evidence: Mapped[str] = mapped_column(Text, default="")
    facts: Mapped[str] = mapped_column(Text, default="")
    possible_explanations: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(32), default="new")
    first_seen_version: Mapped[str] = mapped_column(String(64), default="")
    last_seen_version: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("organisation_id", "identity_key", name="uq_synthetic_discrepancy"),
    )


class SyntheticSourceChange(Base):
    """A recorded field change on one synthetic source."""

    __tablename__ = "synthetic_source_changes"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organisation_id: Mapped[str] = mapped_column(String(64), index=True)
    source_system: Mapped[str] = mapped_column(String(32))
    opportunity_ref: Mapped[str] = mapped_column(String(120), default="")
    field_name: Mapped[str] = mapped_column(String(64), default="")
    previous_value: Mapped[str] = mapped_column(Text, default="")
    current_value: Mapped[str] = mapped_column(Text, default="")
    changed_at: Mapped[str] = mapped_column(String(64), default="")
    workbook_version: Mapped[str] = mapped_column(String(64), default="")
    evidence: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint(
            "organisation_id",
            "source_system",
            "opportunity_ref",
            "field_name",
            "changed_at",
            "current_value",
            name="uq_synthetic_source_change",
        ),
    )


class SyntheticTimeline(Base):
    """Synthetic-only demonstration clock. It is not the machine clock."""

    __tablename__ = "synthetic_timeline"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organisation_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    data_origin: Mapped[str] = mapped_column(String(16), default="synthetic")
    start_date: Mapped[date] = mapped_column(Date)
    current_date: Mapped[date] = mapped_column(Date)
    last_advance_amount: Mapped[int] = mapped_column(Integer, default=0)
    last_advance_unit: Mapped[str] = mapped_column(String(16), default="")
    workbook_version: Mapped[str] = mapped_column(String(64), default="")
    released_event_ids: Mapped[list] = mapped_column(JSON, default=list)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AiInferenceCache(Base):
    """Validated local-AI output keyed by organisation, task, and evidence hash."""

    __tablename__ = "ai_inference_cache"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organisation_id: Mapped[str] = mapped_column(String(64), index=True)
    task_key: Mapped[str] = mapped_column(String(64), index=True)
    evidence_hash: Mapped[str] = mapped_column(String(64), index=True)
    provider: Mapped[str] = mapped_column(String(64), default="")
    model: Mapped[str] = mapped_column(String(128), default="")
    status: Mapped[str] = mapped_column(String(32), default="ready")
    result_json: Mapped[str] = mapped_column(Text, default="")
    message: Mapped[str] = mapped_column(Text, default="")
    data_origin: Mapped[str] = mapped_column(String(16), default="synthetic")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint(
            "organisation_id",
            "task_key",
            "evidence_hash",
            "provider",
            "model",
            name="uq_ai_inference_cache",
        ),
    )
