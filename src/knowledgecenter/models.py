from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def uid() -> str:
    return str(uuid4())


def now() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    username: Mapped[str] = mapped_column(String(80), unique=True)
    display_name: Mapped[str] = mapped_column(String(80), default="", server_default="")
    avatar_icon: Mapped[str] = mapped_column(String(24), default="user", server_default="user")
    avatar_color: Mapped[str] = mapped_column(String(24), default="sage", server_default="sage")
    profile_version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    theme_color: Mapped[str] = mapped_column(String(7), default="#2d624c", server_default="#2d624c")
    theme_mode: Mapped[str] = mapped_column(String(6), default="light", server_default="light")
    theme_version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    password_hash: Mapped[str] = mapped_column(Text)
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Shanghai")
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    membership_version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    legacy_access: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class WebSession(Base):
    __tablename__ = "web_sessions"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    csrf_hash: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Client(Base):
    __tablename__ = "clients"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(120))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    scopes: Mapped[dict] = mapped_column(JSONB, default=dict)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Audit(Base):
    __tablename__ = "audit_events"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    actor_id: Mapped[str] = mapped_column(String(80))
    action: Mapped[str] = mapped_column(String(100))
    object_id: Mapped[str | None] = mapped_column(String(80))
    details: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)


class Idempotency(Base):
    __tablename__ = "idempotency_keys"
    __table_args__ = (UniqueConstraint("actor_id", "key"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    actor_id: Mapped[str] = mapped_column(String(80))
    key: Mapped[str] = mapped_column(String(128))
    fingerprint: Mapped[str] = mapped_column(String(64))
    result: Mapped[dict] = mapped_column(JSONB)
    permissions: Mapped[list] = mapped_column(JSONB, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class TodoList(Base):
    __tablename__ = "todo_lists"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    color: Mapped[str] = mapped_column(String(20), default="#2b6e5f")
    archived: Mapped[bool] = mapped_column(Boolean, default=False)


class Todo(Base):
    __tablename__ = "todo_items"
    __table_args__ = (
        CheckConstraint("NOT (due_date IS NOT NULL AND due_at IS NOT NULL)", name="todo_due_exclusive"),
        CheckConstraint("priority BETWEEN 0 AND 3", name="todo_priority_range"),
        CheckConstraint("status IN ('todo','in_progress','blocked','done','canceled')", name="todo_status"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    list_id: Mapped[str] = mapped_column(ForeignKey("todo_lists.id"), index=True)
    parent_id: Mapped[str | None] = mapped_column(ForeignKey("todo_items.id"))
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(Text, default="")
    tags: Mapped[list] = mapped_column(JSONB, default=list)
    priority: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(20), default="todo", index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    due_date: Mapped[date | None] = mapped_column(Date)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Shanghai")
    assignee_type: Mapped[str] = mapped_column(String(20), default="human")
    assignee_id: Mapped[str | None] = mapped_column(String(80))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str] = mapped_column(String(80))
    updated_by: Mapped[str] = mapped_column(String(80))
    generation: Mapped[int] = mapped_column(Integer, default=0)
    current_run_id: Mapped[str | None] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)


class TodoEvent(Base):
    __tablename__ = "todo_events"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    todo_id: Mapped[str] = mapped_column(ForeignKey("todo_items.id", ondelete="CASCADE"), index=True)
    actor_id: Mapped[str] = mapped_column(String(80))
    kind: Mapped[str] = mapped_column(String(32))
    text: Mapped[str] = mapped_column(Text, default="")
    version: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class TodoRun(Base):
    __tablename__ = "todo_runs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    todo_id: Mapped[str] = mapped_column(ForeignKey("todo_items.id"), index=True)
    actor_id: Mapped[str] = mapped_column(String(80))
    generation: Mapped[int] = mapped_column(Integer)
    lease_until: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    state: Mapped[str] = mapped_column(String(32), default="running")
    result: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Link(Base):
    __tablename__ = "entity_links"
    __table_args__ = (UniqueConstraint("todo_id", "target_type", "target_id"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    todo_id: Mapped[str] = mapped_column(ForeignKey("todo_items.id", ondelete="CASCADE"))
    target_type: Mapped[str] = mapped_column(String(32))
    target_id: Mapped[str] = mapped_column(String(36))


class Book(Base):
    __tablename__ = "books"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    currency: Mapped[str] = mapped_column(String(3), default="CNY")
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Shanghai")


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = (
        UniqueConstraint("book_id", "name", "currency"),
        CheckConstraint(
            "kind IN ('asset','liability','income','expense','equity','exchange')", name="account_kind"
        ),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    book_id: Mapped[str] = mapped_column(ForeignKey("books.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(20))
    benefit_kind: Mapped[str | None] = mapped_column(String(24))
    currency: Mapped[str] = mapped_column(String(3), default="CNY")
    archived: Mapped[bool] = mapped_column(Boolean, default=False)


class LedgerTransaction(Base):
    __tablename__ = "transactions"
    automation_run_id: Mapped[str | None] = mapped_column(ForeignKey("schedule_runs.id"), index=True)
    salary_id: Mapped[str | None] = mapped_column(ForeignKey("salaries.id"), index=True)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    book_id: Mapped[str] = mapped_column(ForeignKey("books.id"), index=True)
    business_date: Mapped[date] = mapped_column(Date, index=True)
    occurred_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    kind: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default="posted")
    merchant: Mapped[str] = mapped_column(String(200), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    amount: Mapped[Decimal] = mapped_column(Numeric(24, 8))
    currency: Mapped[str] = mapped_column(String(3))
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"))
    counter_account_id: Mapped[str | None] = mapped_column(ForeignKey("accounts.id"))
    category: Mapped[str] = mapped_column(String(120), default="其他")
    tags: Mapped[list] = mapped_column(JSONB, default=list)
    project: Mapped[str] = mapped_column(String(120), default="")
    original_id: Mapped[str | None] = mapped_column(ForeignKey("transactions.id"))
    version: Mapped[int] = mapped_column(Integer, default=1)
    draft_data: Mapped[dict | None] = mapped_column(JSONB)
    created_by: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Posting(Base):
    __tablename__ = "postings"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    transaction_id: Mapped[str] = mapped_column(ForeignKey("transactions.id"), index=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), index=True)
    currency: Mapped[str] = mapped_column(String(3))
    amount: Mapped[Decimal] = mapped_column(Numeric(24, 8))


class ImportBatch(Base):
    __tablename__ = "import_batches"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    book_id: Mapped[str] = mapped_column(ForeignKey("books.id"))
    file_hash: Mapped[str] = mapped_column(String(64))
    filename: Mapped[str] = mapped_column(String(240))
    rows: Mapped[list] = mapped_column(JSONB)
    state: Mapped[str] = mapped_column(String(20), default="preview")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class SourceRecord(Base):
    __tablename__ = "source_records"
    __table_args__ = (UniqueConstraint("book_id", "source_key"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    book_id: Mapped[str] = mapped_column(ForeignKey("books.id"))
    batch_id: Mapped[str] = mapped_column(ForeignKey("import_batches.id"))
    source_key: Mapped[str] = mapped_column(String(300))
    transaction_id: Mapped[str] = mapped_column(ForeignKey("transactions.id"))


class Outbox(Base):
    __tablename__ = "outbox"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    kind: Mapped[str] = mapped_column(String(50))
    object_id: Mapped[str] = mapped_column(String(36))
    version: Mapped[int] = mapped_column(Integer)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Library(Base):
    __tablename__ = "libraries"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(String(600), default="", server_default="")
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    directory: Mapped[str] = mapped_column(String(80), unique=True)
    source_id: Mapped[str] = mapped_column(String(36), default=uid)
    online: Mapped[bool] = mapped_column(Boolean, default=False)
    scanned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_scan_id: Mapped[str | None] = mapped_column(String(36))
    scan_generation: Mapped[int] = mapped_column(Integer, default=0)


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (UniqueConstraint("library_id", "source_path"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    library_id: Mapped[str] = mapped_column(ForeignKey("libraries.id"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    parent_id: Mapped[str | None] = mapped_column(ForeignKey("documents.id", ondelete="SET NULL"), index=True)
    labels: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]")
    favorite: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    search_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true", index=True)
    source_path: Mapped[str] = mapped_column(String(800))
    content_hash: Mapped[str] = mapped_column(String(64))
    active_revision: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(32), default="queued")
    error_code: Mapped[str | None] = mapped_column(String(80))
    missing_scans: Mapped[int] = mapped_column(Integer, default=0)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    trashed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    lifecycle_version: Mapped[int] = mapped_column(Integer, default=1)
    purge_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    purge_after_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    purge_error: Mapped[str | None] = mapped_column(String(80))
    byte_size: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class DocumentVersion(Base):
    """Published original snapshots, independent of parser/index revisions."""

    __tablename__ = "document_versions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    content_hash: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(300))
    byte_size: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(24))
    block_map: Mapped[dict | None] = mapped_column(JSONB, deferred=True)
    restored_from: Mapped[str | None] = mapped_column(String(80))
    actor_id: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class DocumentLink(Base):
    """Current outgoing links. Missing targets stay broken, even after a purge."""

    __tablename__ = "document_links"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    content_hash: Mapped[str] = mapped_column(String(64))
    block_id: Mapped[str] = mapped_column(String(36))
    target_id: Mapped[str] = mapped_column(String(36), index=True)
    target_block_id: Mapped[str | None] = mapped_column(String(36))
    embedded: Mapped[bool] = mapped_column(Boolean)
    position: Mapped[int] = mapped_column(Integer)


class PageTemplate(Base):
    """A versioned, user-created snapshot. No dependency on the original staying online."""

    __tablename__ = "page_templates"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, primary_key=True)
    library_id: Mapped[str] = mapped_column(ForeignKey("libraries.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[str] = mapped_column(String(36))
    content_hash: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(100))
    format: Mapped[str] = mapped_column(String(16))
    body: Mapped[str] = mapped_column(Text, deferred=True)
    variables: Mapped[list] = mapped_column(JSONB)
    byte_size: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    archived: Mapped[bool] = mapped_column(Boolean, default=False)


class TemplateUse(Base):
    """Immutable inputs for a template instance, independent of later changes to the draft."""

    __tablename__ = "template_uses"
    draft_id: Mapped[str] = mapped_column(ForeignKey("article_drafts.id", ondelete="CASCADE"), primary_key=True)
    template_id: Mapped[str] = mapped_column(String(36), index=True)
    version: Mapped[int] = mapped_column(Integer)
    properties: Mapped[dict] = mapped_column(JSONB)


class ArticleDraft(Base):
    """Owner-only working copies; terminal rows fence delayed/offline requests."""

    __tablename__ = "article_drafts"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    library_id: Mapped[str] = mapped_column(ForeignKey("libraries.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[str | None] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    parent_id: Mapped[str | None] = mapped_column(ForeignKey("documents.id", ondelete="SET NULL"))
    title: Mapped[str] = mapped_column(String(300), default="")
    source_url: Mapped[str] = mapped_column(String(2000), default="")
    body: Mapped[str] = mapped_column(Text, default="", deferred=True)
    format: Mapped[str] = mapped_column(String(16), default="html")
    search_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    base_hash: Mapped[str | None] = mapped_column(String(64))
    base_version: Mapped[int | None] = mapped_column(Integer)
    block_plan: Mapped[list | None] = mapped_column(JSONB(none_as_null=True), deferred=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    state: Mapped[str] = mapped_column(String(16), default="active", index=True)
    byte_size: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)


class Revision(Base):
    __tablename__ = "revisions"
    __table_args__ = (UniqueConstraint("document_id", "revision"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id"), index=True)
    revision: Mapped[str] = mapped_column(String(64))
    content_hash: Mapped[str | None] = mapped_column(String(64))
    parser_version: Mapped[str] = mapped_column(String(80))
    model_revision: Mapped[str] = mapped_column(String(80))
    chunk_count: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Chunk(Base):
    __tablename__ = "chunks"
    __table_args__ = (UniqueConstraint("document_id", "revision", "position"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id"), index=True)
    revision: Mapped[str] = mapped_column(String(64), index=True)
    position: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    location: Mapped[dict] = mapped_column(JSONB)


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id"), index=True)
    state: Mapped[str] = mapped_column(String(32), default="queued", index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    lease_token: Mapped[str | None] = mapped_column(String(36))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_code: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    embedding_context: Mapped[dict | None] = mapped_column(JSONB)
    embedding_migration_id: Mapped[str | None] = mapped_column(String(36), index=True)
    embedding_usage: Mapped[dict] = mapped_column(JSONB, default=dict)


class EmbeddingProfile(Base):
    __tablename__ = "embedding_profiles"
    __table_args__ = {"schema": "vault"}
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    name: Mapped[str] = mapped_column(String(100))
    config: Mapped[dict] = mapped_column(JSONB)
    version: Mapped[int] = mapped_column(Integer, default=1)
    tested_version: Mapped[int | None] = mapped_column(Integer)
    tested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    vault_id: Mapped[str] = mapped_column(ForeignKey("vault.vaults.id"))
    key_id: Mapped[str] = mapped_column(String(36))
    nonce: Mapped[bytes] = mapped_column(LargeBinary)
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class EmbeddingBinding(Base):
    __tablename__ = "embedding_bindings"
    scope: Mapped[str] = mapped_column(String(16), primary_key=True)
    current: Mapped[dict] = mapped_column(JSONB)
    version: Mapped[int] = mapped_column(Integer, default=1)
    migration_id: Mapped[str | None] = mapped_column(String(36))
    cloud_enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class EmbeddingMigration(Base):
    __tablename__ = "embedding_migrations"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    source: Mapped[dict] = mapped_column(JSONB)
    destination: Mapped[dict] = mapped_column(JSONB)
    state: Mapped[str] = mapped_column(String(24), default="running")
    version: Mapped[int] = mapped_column(Integer, default=1)
    error_code: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Vault(Base):
    __tablename__ = "vaults"
    __table_args__ = {"schema": "vault"}
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), unique=True)
    key_id: Mapped[str] = mapped_column(String(36))
    suspended: Mapped[bool] = mapped_column(Boolean, default=False)
    authorization_version: Mapped[int] = mapped_column(Integer, default=1)


class KeySlot(Base):
    __tablename__ = "key_slots"
    __table_args__ = (UniqueConstraint("wrapping_key_id", "nonce"), {"schema": "vault"})
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    vault_id: Mapped[str] = mapped_column(ForeignKey("vault.vaults.id"))
    key_id: Mapped[str] = mapped_column(String(36))
    kind: Mapped[str] = mapped_column(String(20))
    wrapping_key_id: Mapped[str] = mapped_column(String(36))
    nonce: Mapped[bytes] = mapped_column(LargeBinary)
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary)


class RecoveryDelivery(Base):
    """Temporary encrypted handoff; confirmation retains metadata only."""
    __tablename__ = "recovery_deliveries"
    __table_args__ = (
        CheckConstraint("(confirmed_at IS NULL AND nonce IS NOT NULL AND ciphertext IS NOT NULL) OR "
                        "(confirmed_at IS NOT NULL AND nonce IS NULL AND ciphertext IS NULL)"),
        {"schema": "vault"},
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    vault_id: Mapped[str] = mapped_column(ForeignKey("vault.vaults.id"), unique=True)
    key_id: Mapped[str] = mapped_column(String(36))
    recovery_key_id: Mapped[str] = mapped_column(String(36))
    nonce: Mapped[bytes | None] = mapped_column(LargeBinary)
    ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    downloaded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    downloaded_session: Mapped[str | None] = mapped_column(String(64))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SecretItem(Base):
    __tablename__ = "secret_items"
    __table_args__ = {"schema": "vault"}
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    vault_id: Mapped[str] = mapped_column(ForeignKey("vault.vaults.id"), index=True)
    name: Mapped[str] = mapped_column(String(150))
    kind: Mapped[str] = mapped_column(String(32), default="login")
    category: Mapped[str] = mapped_column(String(100), default="个人")
    hint: Mapped[str] = mapped_column(String(100), default="")
    version: Mapped[int] = mapped_column(Integer, default=1)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class SecretVersion(Base):
    __tablename__ = "secret_versions"
    __table_args__ = (
        UniqueConstraint("secret_id", "version"),
        UniqueConstraint("key_id", "wrap_nonce"),
        {"schema": "vault"},
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    secret_id: Mapped[str] = mapped_column(ForeignKey("vault.secret_items.id"))
    version: Mapped[int] = mapped_column(Integer)
    key_id: Mapped[str] = mapped_column(String(36))
    nonce: Mapped[bytes] = mapped_column(LargeBinary)
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    wrap_nonce: Mapped[bytes] = mapped_column(LargeBinary)
    wrapped_dek: Mapped[bytes] = mapped_column(LargeBinary)


Index("todo_owner_list_status", Todo.owner_id, Todo.list_id, Todo.status)
Index("transaction_book_date", LedgerTransaction.book_id, LedgerTransaction.business_date)


class LedgerAttachment(Base):
    __tablename__ = "ledger_attachments"
    __table_args__ = (UniqueConstraint("transaction_id", "document_id"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    transaction_id: Mapped[str] = mapped_column(ForeignKey("transactions.id"), index=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id"), index=True)


class LedgerCandidate(Base):
    __tablename__ = "ledger_candidates"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    book_id: Mapped[str] = mapped_column(ForeignKey("books.id"), index=True)
    data: Mapped[dict] = mapped_column(JSONB)
    version: Mapped[int] = mapped_column(Integer, default=1)
    state: Mapped[str] = mapped_column(String(20), default="draft")
    converted_id: Mapped[str | None] = mapped_column(ForeignKey("transactions.id"))
    created_by: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class CalendarSchedule(Base):
    __tablename__ = "calendar_schedules"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    # Validated, versioned configuration; monetary configuration is decimal text.
    definition: Mapped[dict] = mapped_column(JSONB)
    action_kind: Mapped[str] = mapped_column(String(24))
    paused: Mapped[bool] = mapped_column(Boolean, default=False)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    pause_reason: Mapped[str] = mapped_column(String(160), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ScheduleRun(Base):
    __tablename__ = "schedule_runs"
    __table_args__ = (UniqueConstraint("schedule_id", "scheduled_at"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    schedule_id: Mapped[str] = mapped_column(ForeignKey("calendar_schedules.id"), index=True)
    scheduled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    snapshot: Mapped[dict] = mapped_column(JSONB)
    state: Mapped[str] = mapped_column(String(24), default="pending")
    result: Mapped[dict] = mapped_column(JSONB, default=dict)
    error: Mapped[str] = mapped_column(String(300), default="")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    version: Mapped[int] = mapped_column(Integer, default=1)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Salary(Base):
    __tablename__ = "salaries"
    __table_args__ = (
        CheckConstraint("state IN ('pending','confirmed','canceled','reversed')", name="salary_state"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    run_id: Mapped[str | None] = mapped_column(ForeignKey("schedule_runs.id"), unique=True)
    book_id: Mapped[str] = mapped_column(ForeignKey("books.id"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    period: Mapped[str] = mapped_column(String(7))
    pay_date: Mapped[date] = mapped_column(Date, index=True)
    config: Mapped[dict] = mapped_column(JSONB)
    totals: Mapped[dict] = mapped_column(JSONB)
    currency: Mapped[str] = mapped_column(String(3))
    net_amount: Mapped[Decimal] = mapped_column(Numeric(24, 8))
    credited_amount: Mapped[Decimal] = mapped_column(Numeric(24, 8))
    state: Mapped[str] = mapped_column(String(24), default="pending")
    version: Mapped[int] = mapped_column(Integer, default=1)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reversal_date: Mapped[date | None] = mapped_column(Date)
    change_reason: Mapped[str] = mapped_column(String(1000), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class SalaryContribution(Base):
    __tablename__ = "salary_contributions"
    __table_args__ = (UniqueConstraint("salary_id", "kind"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    salary_id: Mapped[str] = mapped_column(ForeignKey("salaries.id"), index=True)
    kind: Mapped[str] = mapped_column(String(24))
    currency: Mapped[str] = mapped_column(String(8))
    employee_amount: Mapped[Decimal] = mapped_column(Numeric(24, 8))
    employer_amount: Mapped[Decimal] = mapped_column(Numeric(24, 8))
    employee_credit: Mapped[Decimal] = mapped_column(Numeric(24, 8))
    employer_credit: Mapped[Decimal] = mapped_column(Numeric(24, 8))


class AssistantConnection(Base):
    __tablename__ = "assistant_connections"
    __table_args__ = (Index("uq_assistant_web_connection", "kind", unique=True,
        postgresql_where=text("kind = 'web'")), Index("uq_assistant_speech_connection", "kind", unique=True,
        postgresql_where=text("kind = 'speech'")), {"schema": "vault"})
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    owner_id: Mapped[str] = mapped_column(String(36), index=True)
    visibility: Mapped[str] = mapped_column(String(16), default="private", server_default="private")
    kind: Mapped[str] = mapped_column(String(16))
    name: Mapped[str] = mapped_column(String(100))
    protocol: Mapped[str] = mapped_column(String(32))
    endpoint: Mapped[str] = mapped_column(String(2000))
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    version: Mapped[int] = mapped_column(Integer, default=1)
    config: Mapped[dict] = mapped_column(JSONB, default=dict)
    vault_id: Mapped[str] = mapped_column(ForeignKey("vault.vaults.id"))
    key_id: Mapped[str] = mapped_column(String(36))
    nonce: Mapped[bytes] = mapped_column(LargeBinary)
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AssistantConversation(Base):
    __tablename__ = "assistant_conversations"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    title: Mapped[str] = mapped_column(String(100), default="新对话")
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)


class AssistantRun(Base):
    __tablename__ = "assistant_runs"
    source_scope: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    context_info: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    capability_report: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    queued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    first_event_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_code: Mapped[str | None] = mapped_column(String(80))
    __table_args__ = (UniqueConstraint("owner_id", "request_key"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("assistant_conversations.id"), index=True)
    request_key: Mapped[str] = mapped_column(String(128))
    request_hash: Mapped[str] = mapped_column(String(64))
    prompt: Mapped[str] = mapped_column(Text)
    images: Mapped[list] = mapped_column(JSONB, default=list)
    connection_id: Mapped[str] = mapped_column(String(36))
    connection_version: Mapped[int] = mapped_column(Integer)
    model: Mapped[dict] = mapped_column(JSONB)
    reasoning: Mapped[str] = mapped_column(String(24), default="default")
    modules: Mapped[list] = mapped_column(JSONB)
    external_ids: Mapped[list] = mapped_column(JSONB, default=list)
    state: Mapped[str] = mapped_column(String(32), default="queued", index=True)
    generation: Mapped[int] = mapped_column(Integer, default=1)
    session_hash: Mapped[str] = mapped_column(String(64))
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    context: Mapped[list] = mapped_column(JSONB, default=list)
    blocks: Mapped[list] = mapped_column(JSONB, default=list)
    event_seq: Mapped[int] = mapped_column(Integer, default=0)
    round_count: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    heartbeat_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AssistantSource(Base):
    __tablename__ = "assistant_sources"
    __table_args__ = (CheckConstraint(
        "(COALESCE(reference->>'kind', '') = 'web' AND document_id IS NULL) OR (COALESCE(reference->>'kind', '') <> 'web' AND document_id IS NOT NULL)",
        name="ck_assistant_source_kind"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("assistant_runs.id"), index=True)
    # No document FK: a purged source becomes unavailable, never points at a replacement.
    document_id: Mapped[str | None] = mapped_column(String(36), index=True)
    reference: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AssistantArtifact(Base):
    __tablename__ = "assistant_artifacts"
    __table_args__ = (CheckConstraint("run_id IS NOT NULL OR kind = 'paragraphs'", name="ck_artifact_origin"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    run_id: Mapped[str | None] = mapped_column(ForeignKey("assistant_runs.id"), index=True)
    target_document_id: Mapped[str | None] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(300))
    payload: Mapped[dict] = mapped_column(JSONB)
    source_ids: Mapped[list] = mapped_column(JSONB, default=list)
    state: Mapped[str] = mapped_column(String(20), default="proposed", index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    byte_size: Mapped[int] = mapped_column(Integer, default=0)
    receipt: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AssistantImage(Base):
    __tablename__ = "assistant_images"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    run_id: Mapped[str | None] = mapped_column(ForeignKey("assistant_runs.id"), index=True)
    name: Mapped[str] = mapped_column(String(160))
    mime: Mapped[str] = mapped_column(String(32))
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    size: Mapped[int] = mapped_column(Integer)
    source_hash: Mapped[str] = mapped_column(String(64))
    content: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AssistantEvent(Base):
    __tablename__ = "assistant_events"
    run_id: Mapped[str] = mapped_column(ForeignKey("assistant_runs.id"), primary_key=True)
    seq: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(40))
    payload: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AssistantToolCall(Base):
    __tablename__ = "assistant_tool_calls"
    __table_args__ = (UniqueConstraint("run_id", "ordinal"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    run_id: Mapped[str] = mapped_column(ForeignKey("assistant_runs.id"), index=True)
    ordinal: Mapped[int] = mapped_column(Integer)
    provider_id: Mapped[str] = mapped_column(String(200))
    name: Mapped[str] = mapped_column(String(200))
    source: Mapped[str] = mapped_column(String(36), default="internal")
    connection_version: Mapped[int | None] = mapped_column(Integer)
    schema_hash: Mapped[str] = mapped_column(String(64))
    arguments: Mapped[dict] = mapped_column(JSONB)
    fingerprint: Mapped[str] = mapped_column(String(64))
    preview: Mapped[dict] = mapped_column(JSONB, default=dict)
    state: Mapped[str] = mapped_column(String(24), default="proposed")
    result: Mapped[dict | None] = mapped_column(JSONB)
    approval_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_by: Mapped[str | None] = mapped_column(String(80))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AssistantUsage(Base):
    __tablename__ = "assistant_usage"
    __table_args__ = (UniqueConstraint("run_id", "round"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    run_id: Mapped[str] = mapped_column(ForeignKey("assistant_runs.id"), index=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    connection_id: Mapped[str] = mapped_column(String(36), index=True)
    model: Mapped[str] = mapped_column(String(200))
    protocol: Mapped[str] = mapped_column(String(32))
    round: Mapped[int] = mapped_column(Integer)
    purpose: Mapped[str] = mapped_column(String(24), default="answer", server_default="answer")
    reservation: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    provider_request_id: Mapped[str | None] = mapped_column(String(200))
    input_tokens: Mapped[int | None] = mapped_column(BigInteger)
    output_tokens: Mapped[int | None] = mapped_column(BigInteger)
    cache_read_tokens: Mapped[int | None] = mapped_column(BigInteger)
    cache_write_tokens: Mapped[int | None] = mapped_column(BigInteger)
    uncached_input_tokens: Mapped[int | None] = mapped_column(BigInteger)
    reasoning_tokens: Mapped[int | None] = mapped_column(BigInteger)
    total_tokens: Mapped[int | None] = mapped_column(BigInteger)
    raw_usage: Mapped[dict] = mapped_column(JSONB, default=dict)
    complete: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AssistantServicePolicy(Base):
    __tablename__ = "assistant_service_policies"
    id: Mapped[str] = mapped_column(String(16), primary_key=True, default="global")
    max_running: Mapped[int] = mapped_column(Integer, default=2)
    max_queued: Mapped[int] = mapped_column(Integer, default=20)
    user_requests_per_minute: Mapped[int] = mapped_column(Integer, default=12)
    queue_timeout_seconds: Mapped[int] = mapped_column(Integer, default=180)
    version: Mapped[int] = mapped_column(Integer, default=1)


class AssistantMemorySettings(Base):
    __tablename__ = "assistant_memory_settings"
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    suggestions: Mapped[bool] = mapped_column(Boolean, default=False)
    version: Mapped[int] = mapped_column(Integer, default=1)
    epoch: Mapped[int] = mapped_column(Integer, default=1)


class AssistantMemory(Base):
    __tablename__ = "assistant_memories"
    __table_args__ = (UniqueConstraint("owner_id", "source_run_id"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    state: Mapped[str] = mapped_column(String(16), default="active")
    category: Mapped[str] = mapped_column(String(24), default="preference")
    library_id: Mapped[str | None] = mapped_column(ForeignKey("libraries.id"))
    source_run_id: Mapped[str | None] = mapped_column(ForeignKey("assistant_runs.id"))
    source_conversation_id: Mapped[str | None] = mapped_column(ForeignKey("assistant_conversations.id"))
    version: Mapped[int] = mapped_column(Integer, default=1)
    envelope: Mapped[dict] = mapped_column(JSONB, default=dict)
    dependencies: Mapped[dict] = mapped_column(JSONB, default=dict)
    byte_size: Mapped[int] = mapped_column(Integer, default=0)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AssistantContext(Base):
    __tablename__ = "assistant_contexts"
    conversation_id: Mapped[str] = mapped_column(ForeignKey("assistant_conversations.id"), primary_key=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    pins: Mapped[dict] = mapped_column(JSONB, default=dict)
    checkpoint: Mapped[dict] = mapped_column(JSONB, default=dict)
    covered_ids: Mapped[list] = mapped_column(JSONB, default=list)
    dependencies: Mapped[dict] = mapped_column(JSONB, default=dict)
    memory_epoch: Mapped[int] = mapped_column(Integer, default=1)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AssistantContextSegment(Base):
    __tablename__ = "assistant_context_segments"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("assistant_conversations.id"), index=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    envelope: Mapped[dict] = mapped_column(JSONB)
    source_ids: Mapped[list] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AssistantPolicy(Base):
    __tablename__ = "assistant_policies"
    id: Mapped[str] = mapped_column(String(16), primary_key=True, default="global")
    memory_allowed: Mapped[bool] = mapped_column(Boolean, default=True)
    compaction_allowed: Mapped[bool] = mapped_column(Boolean, default=True)
    summary_connection_id: Mapped[str | None] = mapped_column(String(36))
    version: Mapped[int] = mapped_column(Integer, default=1)


class StorageConnection(Base):
    __tablename__ = "storage_connections"
    __table_args__ = ({"schema": "vault"},)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    name: Mapped[str] = mapped_column(String(100))
    config: Mapped[dict] = mapped_column(JSONB, default=dict)
    version: Mapped[int] = mapped_column(Integer, default=1)
    tested_version: Mapped[int | None] = mapped_column(Integer)
    backup_tested_version: Mapped[int | None] = mapped_column(Integer)
    tested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    vault_id: Mapped[str] = mapped_column(ForeignKey("vault.vaults.id"))
    key_id: Mapped[str] = mapped_column(String(36))
    nonce: Mapped[bytes] = mapped_column(LargeBinary)
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class StorageBinding(Base):
    __tablename__ = "storage_bindings"
    scope: Mapped[str] = mapped_column(String(16), primary_key=True)
    connection_id: Mapped[str | None] = mapped_column(String(36))
    namespace: Mapped[str] = mapped_column(String(100), default="")
    version: Mapped[int] = mapped_column(Integer, default=1)
    migration_id: Mapped[str | None] = mapped_column(String(36))


class BackupDestination(Base):
    __tablename__ = "backup_destinations"
    scope: Mapped[str] = mapped_column(String(16), primary_key=True, default="checkpoints")
    mode: Mapped[str] = mapped_column(String(16))
    connection_id: Mapped[str | None] = mapped_column(String(36))
    namespace: Mapped[str] = mapped_column(String(100))
    version: Mapped[int] = mapped_column(Integer, default=1)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class BackupJob(Base):
    __tablename__ = "backup_jobs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    owner_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    kind: Mapped[str] = mapped_column(String(16))
    state: Mapped[str] = mapped_column(String(16), default="queued", index=True)
    destination: Mapped[dict] = mapped_column(JSONB)
    result: Mapped[dict] = mapped_column(JSONB, default=dict)
    error_code: Mapped[str | None] = mapped_column(String(100))
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class StorageMigration(Base):
    __tablename__ = "storage_migrations"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    scope: Mapped[str] = mapped_column(String(16), default="originals")
    source: Mapped[dict] = mapped_column(JSONB)
    destination: Mapped[dict] = mapped_column(JSONB)
    state: Mapped[str] = mapped_column(String(24), default="inventory", index=True)
    phase: Mapped[str] = mapped_column(String(24), default="inventory")
    version: Mapped[int] = mapped_column(Integer, default=1)
    error_code: Mapped[str | None] = mapped_column(String(100))
    total_files: Mapped[int] = mapped_column(Integer, default=0)
    total_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    copied_files: Mapped[int] = mapped_column(Integer, default=0)
    verified_files: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class StorageMigrationFile(Base):
    __tablename__ = "storage_migration_files"
    migration_id: Mapped[str] = mapped_column(ForeignKey("storage_migrations.id"), primary_key=True)
    path: Mapped[str] = mapped_column(String(1024), primary_key=True)
    byte_size: Mapped[int] = mapped_column(BigInteger)
    checksum: Mapped[str | None] = mapped_column(String(64))
    copied: Mapped[bool] = mapped_column(Boolean, default=False)
    verified: Mapped[bool] = mapped_column(Boolean, default=False)


class MembershipPlan(Base):
    __tablename__ = "membership_plans"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    kind: Mapped[str] = mapped_column(String(16), default="vip")
    name: Mapped[str] = mapped_column(String(80))
    description: Mapped[str] = mapped_column(String(1000), default="")
    limits: Mapped[dict] = mapped_column(JSONB)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class MembershipGrant(Base):
    __tablename__ = "membership_grants"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    plan_id: Mapped[str] = mapped_column(ForeignKey("membership_plans.id"))
    snapshot: Mapped[dict] = mapped_column(JSONB)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"))


class MembershipEvent(Base):
    __tablename__ = "membership_events"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    actor_id: Mapped[str] = mapped_column(String(80))
    action: Mapped[str] = mapped_column(String(40))
    reason: Mapped[str] = mapped_column(String(500))
    details: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)


class CommercialSettings(Base):
    __tablename__ = "commercial_settings"
    id: Mapped[str] = mapped_column(String(16), primary_key=True, default="global")
    registration_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    daily_registration_limit: Mapped[int] = mapped_column(Integer, default=20)
    version: Mapped[int] = mapped_column(Integer, default=1)


class TokenCharge(Base):
    __tablename__ = "token_charges"
    __table_args__ = (
        UniqueConstraint("reference"),
        CheckConstraint("reserved_tokens >= 0 AND charged_tokens >= 0"),
        Index("ix_token_charge_owner_created", "owner_id", "created_at"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    reference: Mapped[str] = mapped_column(String(160))
    quota_period_id: Mapped[str | None] = mapped_column(String(36))
    source: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(200))
    state: Mapped[str] = mapped_column(String(16), default="reserved")
    reserved_tokens: Mapped[int] = mapped_column(BigInteger)
    charged_tokens: Mapped[int] = mapped_column(BigInteger, default=0)
    usage: Mapped[dict] = mapped_column(JSONB, default=dict)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WebToolCharge(Base):
    __tablename__ = "web_tool_charges"
    __table_args__ = (
        UniqueConstraint("reference"),
        CheckConstraint("operation IN ('search', 'fetch')"),
        CheckConstraint("charged_count IN (0, 1)"),
        Index("ix_web_charge_owner_created", "owner_id", "created_at"),
        Index("ix_web_charge_operation_created", "operation", "created_at"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    # Intentionally no run/call FK: deleting chat history must not reset paid usage.
    reference: Mapped[str] = mapped_column(String(160))
    quota_period_id: Mapped[str | None] = mapped_column(String(36))
    run_id: Mapped[str | None] = mapped_column(String(36), index=True)
    connection_id: Mapped[str] = mapped_column(String(36))
    connection_version: Mapped[int] = mapped_column(Integer)
    operation: Mapped[str] = mapped_column(String(16))
    purpose: Mapped[str] = mapped_column(String(16), default="assistant")
    state: Mapped[str] = mapped_column(String(16), default="reserved")
    charged_count: Mapped[int] = mapped_column(Integer, default=0)
    http_status: Mapped[int | None] = mapped_column(Integer)
    result_count: Mapped[int | None] = mapped_column(Integer)
    error_code: Mapped[str | None] = mapped_column(String(80))
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SpeechCharge(Base):
    __tablename__ = "speech_charges"
    __table_args__ = (
        CheckConstraint("purpose IN ('assistant', 'admin_test')"),
        CheckConstraint("state IN ('reserved', 'unknown', 'settled', 'adjusted')"),
        CheckConstraint("duration_ms BETWEEN 1 AND 120000 AND reserved_seconds BETWEEN 1 AND 120"),
        CheckConstraint("charged_seconds >= 0 AND charged_seconds <= reserved_seconds"),
        Index("ix_speech_owner_created", "owner_id", "created_at"),
        Index("ix_speech_state_created", "state", "created_at"),
    )
    # Client request ID survives lost HTTP responses; never reuse it for another upload.
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    quota_period_id: Mapped[str | None] = mapped_column(String(36))
    connection_id: Mapped[str] = mapped_column(String(36))
    connection_version: Mapped[int] = mapped_column(Integer)
    source_hash: Mapped[str] = mapped_column(String(64))
    byte_size: Mapped[int] = mapped_column(Integer)
    duration_ms: Mapped[int] = mapped_column(Integer)
    reserved_seconds: Mapped[int] = mapped_column(Integer)
    charged_seconds: Mapped[int] = mapped_column(Integer, default=0)
    purpose: Mapped[str] = mapped_column(String(16), default="assistant")
    state: Mapped[str] = mapped_column(String(16), default="reserved")
    provider_duration_ms: Mapped[int | None] = mapped_column(Integer)
    provider_request_id: Mapped[str | None] = mapped_column(String(200))
    http_status: Mapped[int | None] = mapped_column(Integer)
    error_code: Mapped[str | None] = mapped_column(String(80))
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Audio is never persisted. Only the owner can recover recent text after a disconnect.
    result_text: Mapped[str | None] = mapped_column(Text, deferred=True)
    result_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)


class DocumentContentUsage(Base):
    __tablename__ = "document_content_usage"
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), primary_key=True)
    content_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    byte_size: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ServiceIntegration(Base):
    __tablename__ = "service_integrations"
    __table_args__ = {"schema": "vault"}
    id: Mapped[str] = mapped_column(String(24), primary_key=True)
    vault_id: Mapped[str] = mapped_column(ForeignKey("vault.vaults.id"))
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    config: Mapped[dict] = mapped_column(JSONB, default=dict)
    key_id: Mapped[str] = mapped_column(String(36))
    nonce: Mapped[bytes] = mapped_column(LargeBinary)
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    version: Mapped[int] = mapped_column(Integer, default=1)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class BillingAccount(Base):
    __tablename__ = "billing_accounts"
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    apple_token: Mapped[str] = mapped_column(String(36), unique=True, default=uid)
    sandbox_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    version: Mapped[int] = mapped_column(Integer, default=1)


class BillingProduct(Base):
    __tablename__ = "billing_products"
    __table_args__ = (UniqueConstraint("provider", "environment", "external_id"),
        CheckConstraint("provider IN ('apple','paddle') AND environment = 'sandbox'"),
        CheckConstraint("amount >= 0 AND months IN (1,12)"))
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    provider: Mapped[str] = mapped_column(String(16))
    environment: Mapped[str] = mapped_column(String(16), default="sandbox")
    external_id: Mapped[str] = mapped_column(String(200))
    plan_id: Mapped[str] = mapped_column(ForeignKey("membership_plans.id"))
    name: Mapped[str] = mapped_column(String(100))
    snapshot: Mapped[dict] = mapped_column(JSONB)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    currency: Mapped[str] = mapped_column(String(3))
    months: Mapped[int] = mapped_column(Integer)
    quota_mode: Mapped[str] = mapped_column(String(16), default="month")
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class BillingSubscription(Base):
    __tablename__ = "billing_subscriptions"
    __table_args__ = (UniqueConstraint("provider", "environment", "external_id"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    provider: Mapped[str] = mapped_column(String(16))
    environment: Mapped[str] = mapped_column(String(16), default="sandbox")
    external_id: Mapped[str] = mapped_column(String(200))
    product_id: Mapped[str] = mapped_column(ForeignKey("billing_products.id"))
    snapshot: Mapped[dict] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(32), default="pending")
    auto_renew: Mapped[bool | None] = mapped_column(Boolean)
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    quota_anchor: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    grace_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    reconciled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_check_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    last_error: Mapped[str | None] = mapped_column(String(80))
    version: Mapped[int] = mapped_column(Integer, default=1)


class BillingOrder(Base):
    __tablename__ = "billing_orders"
    __table_args__ = (UniqueConstraint("owner_id", "request_key"), UniqueConstraint("provider", "environment", "external_id"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    request_key: Mapped[str] = mapped_column(String(128))
    provider: Mapped[str] = mapped_column(String(16))
    environment: Mapped[str] = mapped_column(String(16), default="sandbox")
    product_id: Mapped[str] = mapped_column(ForeignKey("billing_products.id"))
    snapshot: Mapped[dict] = mapped_column(JSONB)
    external_id: Mapped[str | None] = mapped_column(String(200))
    state: Mapped[str] = mapped_column(String(24), default="created")
    error_code: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class BillingTransaction(Base):
    __tablename__ = "billing_transactions"
    __table_args__ = (UniqueConstraint("provider", "environment", "external_id"),
        CheckConstraint("amount >= 0 AND refunded_amount >= 0 AND refunded_amount <= amount"))
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    subscription_id: Mapped[str] = mapped_column(ForeignKey("billing_subscriptions.id"))
    provider: Mapped[str] = mapped_column(String(16))
    environment: Mapped[str] = mapped_column(String(16), default="sandbox")
    external_id: Mapped[str] = mapped_column(String(200))
    product_id: Mapped[str] = mapped_column(ForeignKey("billing_products.id"))
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    currency: Mapped[str] = mapped_column(String(3))
    refunded_amount: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=0)
    state: Mapped[str] = mapped_column(String(24), default="paid")
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class BillingEvent(Base):
    __tablename__ = "billing_events"
    __table_args__ = (UniqueConstraint("provider", "environment", "external_id"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    provider: Mapped[str] = mapped_column(String(16))
    environment: Mapped[str] = mapped_column(String(16), default="sandbox")
    external_id: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(100))
    # Only validated, bounded billing fields. Never retain raw signatures or payment credentials.
    facts: Mapped[dict] = mapped_column(JSONB)
    state: Mapped[str] = mapped_column(String(24), default="queued")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error_code: Mapped[str | None] = mapped_column(String(80))
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class BillingQuotaPeriod(Base):
    __tablename__ = "billing_quota_periods"
    __table_args__ = (UniqueConstraint("subscription_id", "starts_at"), CheckConstraint("ends_at > starts_at"))
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    subscription_id: Mapped[str] = mapped_column(ForeignKey("billing_subscriptions.id"))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    snapshot: Mapped[dict] = mapped_column(JSONB)


class AccountContact(Base):
    __tablename__ = "account_contacts"
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    email: Mapped[str | None] = mapped_column(String(254), unique=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(Integer, default=1)


class AccountChallenge(Base):
    __tablename__ = "account_challenges"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    purpose: Mapped[str] = mapped_column(String(16))
    email: Mapped[str] = mapped_column(String(254))
    password_fingerprint: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class MailDelivery(Base):
    __tablename__ = "mail_deliveries"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    challenge_id: Mapped[str | None] = mapped_column(ForeignKey("account_challenges.id"))
    payload: Mapped[bytes | None] = mapped_column(LargeBinary)
    state: Mapped[str] = mapped_column(String(24), default="queued")
    error_code: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PublicRateLimit(Base):
    __tablename__ = "public_rate_limits"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    count: Mapped[int] = mapped_column(Integer, default=0)
