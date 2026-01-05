"""File index models with vector embeddings."""

from datetime import datetime
from sqlalchemy import (
    Column, String, DateTime, BigInteger, Boolean, Text, ForeignKey,
    Index, JSON, Enum as SQLEnum
)
from sqlalchemy.orm import relationship
import uuid
import enum

from ..core.database import Base, is_sqlite

# Use String for UUID on SQLite, proper UUID on PostgreSQL
if is_sqlite:
    from sqlalchemy import String as UUIDType
    def uuid_column(**kwargs):
        return Column(String(36), **kwargs)
else:
    from sqlalchemy.dialects.postgresql import UUID
    def uuid_column(**kwargs):
        return Column(UUID(as_uuid=True), **kwargs)


class StorageType(str, enum.Enum):
    """Types of storage sources."""
    LOCAL = "local"           # Local Windows/Mac/Linux filesystem
    ONEDRIVE = "onedrive"     # Microsoft OneDrive
    GOOGLE_DRIVE = "gdrive"   # Google Drive
    IDRIVE = "idrive"         # iDrive (S3-compatible)
    DROPBOX = "dropbox"       # Dropbox (future)
    S3 = "s3"                 # Generic S3 (future)


class StorageSource(Base):
    """A storage source (local drive, cloud account, etc.)."""

    __tablename__ = "storage_sources"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String(36), ForeignKey("users.id"), nullable=False)

    name = Column(String(255), nullable=False)  # "My OneDrive", "Work Laptop", etc.
    storage_type = Column(SQLEnum(StorageType), nullable=False)

    # Connection details (encrypted in production)
    credentials = Column(JSON)  # OAuth tokens, API keys, etc.
    root_path = Column(String(1024))  # Base path for local, folder ID for cloud

    # Sync settings
    is_active = Column(Boolean, default=True)
    last_sync_at = Column(DateTime)
    sync_cursor = Column(String(1024))  # Delta token for incremental sync

    # Stats
    total_files = Column(BigInteger, default=0)
    total_size_bytes = Column(BigInteger, default=0)

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    user = relationship("User", back_populates="storage_sources")
    files = relationship("FileIndex", back_populates="storage_source", cascade="all, delete-orphan")


class Device(Base):
    """A device/computer running the local sync client."""

    __tablename__ = "devices"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String(36), ForeignKey("users.id"), nullable=False)

    name = Column(String(255), nullable=False)  # "Gaming PC", "Work Laptop"
    hostname = Column(String(255))
    platform = Column(String(50))  # windows, darwin, linux

    # Client info
    client_version = Column(String(50))
    last_seen_at = Column(DateTime)
    is_online = Column(Boolean, default=False)

    # API key for client auth
    api_key_hash = Column(String(255))

    created_at = Column(DateTime, default=datetime.utcnow)

    # Relationships
    user = relationship("User", back_populates="devices")


class FileIndex(Base):
    """Indexed file with AI-extracted metadata and vector embedding."""

    __tablename__ = "file_index"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String(36), ForeignKey("users.id"), nullable=False)
    storage_source_id = Column(String(36), ForeignKey("storage_sources.id"), nullable=False)

    # File identification
    file_path = Column(String(2048), nullable=False)  # Full path or cloud file ID
    filename = Column(String(512), nullable=False)
    extension = Column(String(50))
    mime_type = Column(String(128))

    # File metadata
    size_bytes = Column(BigInteger)
    created_at_source = Column(DateTime)  # File creation time
    modified_at_source = Column(DateTime)  # File modification time
    content_hash = Column(String(64))  # SHA-256 for deduplication

    # AI-extracted metadata
    document_type = Column(String(100))  # invoice, contract, report, etc.
    document_subtype = Column(String(100))
    summary = Column(Text)

    # Entities extracted
    project_name = Column(String(255))
    client_name = Column(String(255))
    # Store as JSON for SQLite compatibility (ARRAY not supported)
    people = Column(JSON)  # ["John Smith", "Jane Doe"]
    companies = Column(JSON)
    dates_mentioned = Column(JSON)
    amounts = Column(JSON)

    # Searchable content
    keywords = Column(JSON)
    content_preview = Column(Text)  # First ~1000 chars
    full_text = Column(Text)  # Full extracted text for FTS

    # Vector embedding stored as JSON for SQLite (list of floats)
    # For PostgreSQL with pgvector, this would be Vector(1024)
    embedding = Column(JSON)

    # Confidence and status
    ai_confidence = Column(BigInteger)  # 0-100
    is_analyzed = Column(Boolean, default=False)
    analysis_error = Column(Text)

    # Timestamps
    indexed_at = Column(DateTime, default=datetime.utcnow)
    analyzed_at = Column(DateTime)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    user = relationship("User", back_populates="files")
    storage_source = relationship("StorageSource", back_populates="files")

    # Indexes for fast search
    __table_args__ = (
        Index("ix_file_index_user_path", "user_id", "file_path"),
        Index("ix_file_index_document_type", "document_type"),
        Index("ix_file_index_project", "project_name"),
        Index("ix_file_index_client", "client_name"),
        Index("ix_file_index_modified", "modified_at_source"),
    )
