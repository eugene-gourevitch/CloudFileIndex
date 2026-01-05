"""Celery background tasks for indexing and sync."""

import asyncio
from datetime import datetime
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .celery_app import celery_app
from ..core.database import AsyncSessionLocal
from ..models.file_index import FileIndex, StorageSource, StorageType
from ..services.ai_service import AIService
from ..services.storage.onedrive import OneDriveService
from ..services.storage.google_drive import GoogleDriveService
from ..services.storage.idrive import IDriveService


def run_async(coro):
    """Helper to run async code in sync context."""
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


@celery_app.task(bind=True, max_retries=3)
def analyze_single_file(self, file_id: str):
    """Analyze a single file with AI."""
    return run_async(_analyze_single_file(file_id))


async def _analyze_single_file(file_id: str):
    """Async implementation of single file analysis."""
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(FileIndex).where(FileIndex.id == file_id)
        )
        file_idx = result.scalar_one_or_none()

        if not file_idx:
            return {"error": "File not found"}

        # Get content to analyze
        content = file_idx.content_preview or file_idx.full_text or ""

        if not content:
            file_idx.is_analyzed = True
            file_idx.analysis_error = "No content available"
            await db.commit()
            return {"error": "No content"}

        # Run AI analysis
        ai_service = AIService()
        analysis = await ai_service.analyze_content(
            filename=file_idx.filename,
            extension=file_idx.extension or "",
            content=content,
            size_bytes=file_idx.size_bytes or 0
        )

        # Update file with analysis results
        file_idx.document_type = analysis.get("document_type")
        file_idx.document_subtype = analysis.get("document_subtype")
        file_idx.summary = analysis.get("summary")
        file_idx.project_name = analysis.get("project_name")
        file_idx.client_name = analysis.get("client_name")
        file_idx.keywords = analysis.get("keywords", [])
        file_idx.people = analysis.get("people", [])
        file_idx.companies = analysis.get("companies", [])
        file_idx.dates_mentioned = analysis.get("dates_mentioned", [])
        file_idx.amounts = analysis.get("amounts", [])
        file_idx.ai_confidence = int(analysis.get("confidence", 0) * 100)
        file_idx.is_analyzed = True
        file_idx.analyzed_at = datetime.utcnow()

        await db.commit()

        return {"status": "analyzed", "file_id": file_id}


@celery_app.task(bind=True)
def analyze_pending_files(self, source_id: str, batch_size: int = 50):
    """Analyze all pending files for a source."""
    return run_async(_analyze_pending_files(source_id, batch_size))


async def _analyze_pending_files(source_id: str, batch_size: int):
    """Async implementation of batch analysis."""
    async with AsyncSessionLocal() as db:
        # Get pending files
        result = await db.execute(
            select(FileIndex)
            .where(FileIndex.storage_source_id == source_id)
            .where(FileIndex.is_analyzed == False)
            .limit(batch_size)
        )
        files = result.scalars().all()

        if not files:
            return {"status": "no_pending_files"}

        ai_service = AIService()
        analyzed = 0
        errors = 0

        for file_idx in files:
            try:
                content = file_idx.content_preview or file_idx.full_text or ""

                if content:
                    analysis = await ai_service.analyze_content(
                        filename=file_idx.filename,
                        extension=file_idx.extension or "",
                        content=content,
                        size_bytes=file_idx.size_bytes or 0
                    )

                    file_idx.document_type = analysis.get("document_type")
                    file_idx.document_subtype = analysis.get("document_subtype")
                    file_idx.summary = analysis.get("summary")
                    file_idx.project_name = analysis.get("project_name")
                    file_idx.client_name = analysis.get("client_name")
                    file_idx.keywords = analysis.get("keywords", [])
                    file_idx.people = analysis.get("people", [])
                    file_idx.companies = analysis.get("companies", [])
                    file_idx.dates_mentioned = analysis.get("dates_mentioned", [])
                    file_idx.amounts = analysis.get("amounts", [])
                    file_idx.ai_confidence = int(analysis.get("confidence", 0) * 100)

                file_idx.is_analyzed = True
                file_idx.analyzed_at = datetime.utcnow()
                analyzed += 1

            except Exception as e:
                file_idx.analysis_error = str(e)
                errors += 1

        await db.commit()

        # Queue more if there are still pending
        result = await db.execute(
            select(FileIndex)
            .where(FileIndex.storage_source_id == source_id)
            .where(FileIndex.is_analyzed == False)
            .limit(1)
        )
        if result.scalar_one_or_none():
            analyze_pending_files.delay(source_id, batch_size)

        return {"analyzed": analyzed, "errors": errors}


@celery_app.task(bind=True, max_retries=3)
def sync_storage_source(self, source_id: str, full_sync: bool = False):
    """Sync files from a storage source."""
    return run_async(_sync_storage_source(source_id, full_sync))


async def _sync_storage_source(source_id: str, full_sync: bool):
    """Async implementation of storage sync."""
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(StorageSource).where(StorageSource.id == source_id)
        )
        source = result.scalar_one_or_none()

        if not source:
            return {"error": "Source not found"}

        if source.storage_type == StorageType.ONEDRIVE:
            return await _sync_onedrive(db, source, full_sync)
        elif source.storage_type == StorageType.GOOGLE_DRIVE:
            return await _sync_google_drive(db, source, full_sync)
        elif source.storage_type == StorageType.IDRIVE:
            return await _sync_idrive(db, source, full_sync)
        else:
            return {"error": f"Unsupported storage type: {source.storage_type}"}


async def _sync_onedrive(db: AsyncSession, source: StorageSource, full_sync: bool):
    """Sync OneDrive files."""
    service = OneDriveService()
    credentials = source.credentials or {}

    # Refresh token if needed
    access_token = credentials.get("access_token")
    refresh_token = credentials.get("refresh_token")

    if refresh_token:
        new_tokens = await service.refresh_token(refresh_token)
        if new_tokens:
            source.credentials = new_tokens
            access_token = new_tokens.get("access_token")
            await db.commit()

    if not access_token:
        return {"error": "No valid access token"}

    # Get files
    delta_token = None if full_sync else source.sync_cursor
    files, new_delta_token = await service.list_files(access_token, delta_token=delta_token)

    added = 0
    for file_data in files:
        if file_data.get("file"):  # Skip folders
            # Check if exists
            result = await db.execute(
                select(FileIndex)
                .where(FileIndex.storage_source_id == str(source.id))
                .where(FileIndex.file_path == file_data["id"])
            )
            existing = result.scalar_one_or_none()

            if not existing:
                file_idx = FileIndex(
                    user_id=source.user_id,
                    storage_source_id=source.id,
                    file_path=file_data["id"],
                    filename=file_data["name"],
                    extension="." + file_data["name"].rsplit(".", 1)[-1] if "." in file_data["name"] else None,
                    size_bytes=file_data.get("size"),
                    modified_at_source=file_data.get("lastModifiedDateTime"),
                )
                db.add(file_idx)
                added += 1

    source.sync_cursor = new_delta_token
    source.last_sync_at = datetime.utcnow()
    source.total_files = (source.total_files or 0) + added
    await db.commit()

    # Queue analysis
    if added > 0:
        analyze_pending_files.delay(str(source.id))

    return {"added": added, "source": "onedrive"}


async def _sync_google_drive(db: AsyncSession, source: StorageSource, full_sync: bool):
    """Sync Google Drive files."""
    service = GoogleDriveService()
    credentials = source.credentials or {}

    # Refresh token if needed
    access_token = credentials.get("access_token")
    refresh_token = credentials.get("refresh_token")

    if refresh_token:
        new_tokens = await service.refresh_token(refresh_token)
        if new_tokens:
            credentials.update(new_tokens)
            source.credentials = credentials
            access_token = new_tokens.get("access_token")
            await db.commit()

    if not access_token:
        return {"error": "No valid access token"}

    # Get files
    files = await service.list_all_files(access_token)

    added = 0
    for file_data in files:
        # Check if exists
        result = await db.execute(
            select(FileIndex)
            .where(FileIndex.storage_source_id == str(source.id))
            .where(FileIndex.file_path == file_data["id"])
        )
        existing = result.scalar_one_or_none()

        if not existing:
            file_idx = FileIndex(
                user_id=source.user_id,
                storage_source_id=source.id,
                file_path=file_data["id"],
                filename=file_data["name"],
                extension="." + file_data["name"].rsplit(".", 1)[-1] if "." in file_data["name"] else None,
                mime_type=file_data.get("mimeType"),
                size_bytes=int(file_data.get("size", 0)) if file_data.get("size") else None,
                modified_at_source=file_data.get("modifiedTime"),
                content_hash=file_data.get("md5Checksum"),
            )
            db.add(file_idx)
            added += 1

    source.last_sync_at = datetime.utcnow()
    source.total_files = len(files)
    await db.commit()

    # Queue analysis
    if added > 0:
        analyze_pending_files.delay(str(source.id))

    return {"added": added, "total": len(files), "source": "gdrive"}


async def _sync_idrive(db: AsyncSession, source: StorageSource, full_sync: bool):
    """Sync iDrive files."""
    credentials = source.credentials or {}
    service = IDriveService.from_credentials(credentials)

    if not service.is_configured:
        return {"error": "iDrive not configured"}

    bucket = credentials.get("bucket")
    if not bucket:
        # List buckets and use first one
        buckets = service.list_buckets()
        if buckets:
            bucket = buckets[0]["name"]
        else:
            return {"error": "No buckets found"}

    # Get files
    files = service.list_all_files(bucket)

    added = 0
    for file_data in files:
        # Check if exists
        result = await db.execute(
            select(FileIndex)
            .where(FileIndex.storage_source_id == str(source.id))
            .where(FileIndex.file_path == file_data["key"])
        )
        existing = result.scalar_one_or_none()

        if not existing:
            filename = file_data["key"].rsplit("/", 1)[-1]
            file_idx = FileIndex(
                user_id=source.user_id,
                storage_source_id=source.id,
                file_path=file_data["key"],
                filename=filename,
                extension="." + filename.rsplit(".", 1)[-1] if "." in filename else None,
                size_bytes=file_data.get("size"),
                modified_at_source=file_data.get("modified_at"),
                content_hash=file_data.get("etag"),
            )
            db.add(file_idx)
            added += 1

    source.last_sync_at = datetime.utcnow()
    source.total_files = len(files)
    await db.commit()

    # Queue analysis
    if added > 0:
        analyze_pending_files.delay(str(source.id))

    return {"added": added, "total": len(files), "source": "idrive"}
