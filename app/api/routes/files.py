"""File indexing routes - for client uploads."""

from typing import Optional, List
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete
from pydantic import BaseModel

from ...core.database import get_db
from ...models.user import User
from ...models.file_index import FileIndex, StorageSource, Device
from ..deps import get_current_user, get_device_from_api_key

router = APIRouter(prefix="/files", tags=["files"])


class FileUpload(BaseModel):
    """File metadata for indexing."""
    file_path: str
    filename: str
    extension: Optional[str] = None
    mime_type: Optional[str] = None
    size_bytes: Optional[int] = None
    created_at: Optional[datetime] = None
    modified_at: Optional[datetime] = None
    content_hash: Optional[str] = None
    content_preview: Optional[str] = None  # First ~1000 chars of content


class FileBatchUpload(BaseModel):
    """Batch upload of file metadata."""
    source_id: str
    files: List[FileUpload]


class FileResponse(BaseModel):
    """File response."""
    id: str
    filename: str
    file_path: str
    document_type: Optional[str]
    summary: Optional[str]
    is_analyzed: bool

    class Config:
        from_attributes = True


@router.post("/batch", response_model=dict)
async def upload_file_batch(
    batch: FileBatchUpload,
    device: Device = Depends(get_device_from_api_key),
    db: AsyncSession = Depends(get_db)
):
    """
    Upload a batch of file metadata from a local client.

    This is used by the desktop sync client to send file info
    to the cloud for indexing and AI analysis.
    """
    # Verify source belongs to device's user
    result = await db.execute(
        select(StorageSource)
        .where(StorageSource.id == batch.source_id)
        .where(StorageSource.user_id == device.user_id)
    )
    source = result.scalar_one_or_none()

    if not source:
        raise HTTPException(status_code=404, detail="Source not found")

    added = 0
    updated = 0
    errors = []

    for file_data in batch.files:
        try:
            # Check if file already exists
            result = await db.execute(
                select(FileIndex)
                .where(FileIndex.storage_source_id == batch.source_id)
                .where(FileIndex.file_path == file_data.file_path)
            )
            existing = result.scalar_one_or_none()

            if existing:
                # Update if content hash changed
                if file_data.content_hash and existing.content_hash != file_data.content_hash:
                    existing.filename = file_data.filename
                    existing.extension = file_data.extension
                    existing.mime_type = file_data.mime_type
                    existing.size_bytes = file_data.size_bytes
                    existing.modified_at_source = file_data.modified_at
                    existing.content_hash = file_data.content_hash
                    existing.content_preview = file_data.content_preview
                    existing.is_analyzed = False  # Re-analyze
                    updated += 1
            else:
                # Create new
                file_index = FileIndex(
                    user_id=device.user_id,
                    storage_source_id=batch.source_id,
                    file_path=file_data.file_path,
                    filename=file_data.filename,
                    extension=file_data.extension,
                    mime_type=file_data.mime_type,
                    size_bytes=file_data.size_bytes,
                    created_at_source=file_data.created_at,
                    modified_at_source=file_data.modified_at,
                    content_hash=file_data.content_hash,
                    content_preview=file_data.content_preview,
                )
                db.add(file_index)
                added += 1

        except Exception as e:
            errors.append({"file": file_data.file_path, "error": str(e)})

    await db.commit()

    # Update source stats
    source.total_files = added + updated + (source.total_files or 0)
    source.last_sync_at = datetime.utcnow()
    await db.commit()

    # Queue AI analysis for new/updated files
    from ...workers.tasks import analyze_pending_files
    analyze_pending_files.delay(str(source.id))

    return {
        "added": added,
        "updated": updated,
        "errors": errors,
        "total_in_batch": len(batch.files)
    }


@router.delete("/batch")
async def delete_files_batch(
    source_id: str,
    file_paths: List[str],
    device: Device = Depends(get_device_from_api_key),
    db: AsyncSession = Depends(get_db)
):
    """Delete files that no longer exist on the source."""
    # Verify source belongs to device's user
    result = await db.execute(
        select(StorageSource)
        .where(StorageSource.id == source_id)
        .where(StorageSource.user_id == device.user_id)
    )
    source = result.scalar_one_or_none()

    if not source:
        raise HTTPException(status_code=404, detail="Source not found")

    # Delete files
    result = await db.execute(
        delete(FileIndex)
        .where(FileIndex.storage_source_id == source_id)
        .where(FileIndex.file_path.in_(file_paths))
    )

    await db.commit()

    return {"deleted": result.rowcount}


@router.get("/{file_id}", response_model=dict)
async def get_file_details(
    file_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Get full details for a file."""
    result = await db.execute(
        select(FileIndex, StorageSource)
        .join(StorageSource)
        .where(FileIndex.id == file_id)
        .where(FileIndex.user_id == user.id)
    )
    row = result.first()

    if not row:
        raise HTTPException(status_code=404, detail="File not found")

    file_idx, source = row

    return {
        "id": str(file_idx.id),
        "filename": file_idx.filename,
        "file_path": file_idx.file_path,
        "extension": file_idx.extension,
        "mime_type": file_idx.mime_type,
        "size_bytes": file_idx.size_bytes,
        "created_at": file_idx.created_at_source,
        "modified_at": file_idx.modified_at_source,
        "content_hash": file_idx.content_hash,

        # AI metadata
        "document_type": file_idx.document_type,
        "document_subtype": file_idx.document_subtype,
        "summary": file_idx.summary,
        "project_name": file_idx.project_name,
        "client_name": file_idx.client_name,
        "keywords": file_idx.keywords,
        "people": file_idx.people,
        "companies": file_idx.companies,
        "dates_mentioned": file_idx.dates_mentioned,
        "amounts": file_idx.amounts,
        "ai_confidence": file_idx.ai_confidence,
        "is_analyzed": file_idx.is_analyzed,

        # Source info
        "source": {
            "id": str(source.id),
            "name": source.name,
            "type": source.storage_type.value,
        }
    }


@router.post("/{file_id}/analyze")
async def trigger_analysis(
    file_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Trigger AI analysis for a specific file."""
    result = await db.execute(
        select(FileIndex)
        .where(FileIndex.id == file_id)
        .where(FileIndex.user_id == user.id)
    )
    file_idx = result.scalar_one_or_none()

    if not file_idx:
        raise HTTPException(status_code=404, detail="File not found")

    # Queue analysis
    from ...workers.tasks import analyze_single_file
    task = analyze_single_file.delay(str(file_idx.id))

    return {"status": "queued", "task_id": task.id}
