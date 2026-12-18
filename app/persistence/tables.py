"""Schema. Every table carries `tenant`; uniqueness is always per tenant."""
from sqlalchemy import (JSON, Boolean, Column, DateTime, Float, Integer, MetaData, String,
                        Table, UniqueConstraint)

metadata = MetaData()

batches = Table(
    "ingest_batches", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("tenant", String(64), nullable=False),
    Column("kind", String(16), nullable=False),
    Column("content_hash", String(64), nullable=False),
    Column("received_at", DateTime(timezone=True), nullable=False),
    Column("n_records", Integer), Column("n_new", Integer),
    Column("n_duplicate", Integer), Column("n_quarantined", Integer),
    UniqueConstraint("tenant", "kind", "content_hash"),
)

source_records = Table(
    "source_records", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("tenant", String(64), nullable=False, index=True),
    Column("member_id", String(64), nullable=False),
    Column("content_hash", String(64), nullable=False),
    Column("snapshot_date", String(10)),
    Column("data", JSON, nullable=False),
    Column("flags", JSON, nullable=False),
    Column("batch_id", Integer),
    UniqueConstraint("tenant", "content_hash"),
)

quarantine = Table(
    "quarantine", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("tenant", String(64), nullable=False, index=True),
    Column("kind", String(16), nullable=False),
    Column("content_hash", String(64), nullable=False),
    Column("reasons", JSON, nullable=False),
    Column("payload", JSON),
    Column("batch_id", Integer),
    Column("created_at", DateTime(timezone=True)),
    UniqueConstraint("tenant", "content_hash"),
)

claims = Table(
    "claims", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("tenant", String(64), nullable=False, index=True),
    Column("member_id", String(64), nullable=False),
    Column("content_hash", String(64), nullable=False),
    Column("data", JSON, nullable=False),
    UniqueConstraint("tenant", "content_hash"),
)

golden_members = Table(
    "golden_members", metadata,
    Column("tenant", String(64), primary_key=True),
    Column("golden_id", String(32), primary_key=True),
    Column("care_manager_key", String(128), index=True),
    Column("suppressed", Boolean, nullable=False),
    Column("score", Float),
    Column("data", JSON, nullable=False),
)

member_links = Table(
    "member_links", metadata,
    Column("tenant", String(64), primary_key=True),
    Column("member_id", String(64), primary_key=True),
    Column("golden_id", String(32), nullable=False),
)

review_queue = Table(
    "review_queue", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("tenant", String(64), nullable=False, index=True),
    Column("member_a", String(64)), Column("member_b", String(64)),
    Column("reason", String(128)),
)

review_resolutions = Table(
    "review_resolutions", metadata,
    Column("tenant", String(64), primary_key=True),
    Column("member_a", String(64), primary_key=True),
    Column("member_b", String(64), primary_key=True),
    Column("decision", String(32), nullable=False),
    Column("resolved_at", DateTime(timezone=True), nullable=False),
)

merge_audit = Table(
    "merge_audit", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("tenant", String(64), nullable=False, index=True),
    Column("golden_id", String(32), index=True),
    Column("entry", JSON, nullable=False),
)

tenant_state = Table(
    "tenant_state", metadata,
    Column("tenant", String(64), primary_key=True),
    Column("last_ingest_at", DateTime(timezone=True)),
    Column("last_rebuild_at", DateTime(timezone=True)),
)
