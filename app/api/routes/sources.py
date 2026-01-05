"""Storage source management routes."""

from typing import Optional, List
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from pydantic import BaseModel

from ...core.database import get_db
from ...models.user import User
from ...models.file_index import StorageSource, StorageType
from ..deps import get_current_user

router = APIRouter(prefix="/sources", tags=["sources"])


class StorageSourceCreate(BaseModel):
    """Create a new storage source."""
    name: str
    storage_type: StorageType
    root_path: Optional[str] = None  # For local sources


class StorageSourceResponse(BaseModel):
    """Storage source response."""
    id: str
    name: str
    storage_type: str
    root_path: Optional[str]
    is_active: bool
    last_sync_at: Optional[datetime]
    total_files: int
    total_size_bytes: int
    created_at: datetime

    class Config:
        from_attributes = True


class StorageSourceUpdate(BaseModel):
    """Update storage source."""
    name: Optional[str] = None
    is_active: Optional[bool] = None


class OAuthStartResponse(BaseModel):
    """OAuth flow start response."""
    auth_url: str
    state: str


class OAuthCallbackRequest(BaseModel):
    """OAuth callback data."""
    code: str
    state: str


@router.get("", response_model=List[StorageSourceResponse])
async def list_sources(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """List all storage sources for the current user."""
    result = await db.execute(
        select(StorageSource)
        .where(StorageSource.user_id == user.id)
        .order_by(StorageSource.created_at.desc())
    )
    sources = result.scalars().all()

    return [
        StorageSourceResponse(
            id=str(s.id),
            name=s.name,
            storage_type=s.storage_type.value,
            root_path=s.root_path,
            is_active=s.is_active,
            last_sync_at=s.last_sync_at,
            total_files=s.total_files,
            total_size_bytes=s.total_size_bytes,
            created_at=s.created_at
        )
        for s in sources
    ]


@router.post("", response_model=StorageSourceResponse)
async def create_source(
    source_data: StorageSourceCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Create a new storage source (for local sources)."""
    if source_data.storage_type != StorageType.LOCAL:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Use OAuth endpoints for cloud storage sources"
        )

    source = StorageSource(
        user_id=user.id,
        name=source_data.name,
        storage_type=source_data.storage_type,
        root_path=source_data.root_path,
    )
    db.add(source)
    await db.commit()
    await db.refresh(source)

    return StorageSourceResponse(
        id=str(source.id),
        name=source.name,
        storage_type=source.storage_type.value,
        root_path=source.root_path,
        is_active=source.is_active,
        last_sync_at=source.last_sync_at,
        total_files=source.total_files,
        total_size_bytes=source.total_size_bytes,
        created_at=source.created_at
    )


@router.get("/{source_id}", response_model=StorageSourceResponse)
async def get_source(
    source_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Get a specific storage source."""
    result = await db.execute(
        select(StorageSource)
        .where(StorageSource.id == source_id)
        .where(StorageSource.user_id == user.id)
    )
    source = result.scalar_one_or_none()

    if not source:
        raise HTTPException(status_code=404, detail="Source not found")

    return StorageSourceResponse(
        id=str(source.id),
        name=source.name,
        storage_type=source.storage_type.value,
        root_path=source.root_path,
        is_active=source.is_active,
        last_sync_at=source.last_sync_at,
        total_files=source.total_files,
        total_size_bytes=source.total_size_bytes,
        created_at=source.created_at
    )


@router.patch("/{source_id}", response_model=StorageSourceResponse)
async def update_source(
    source_id: str,
    update_data: StorageSourceUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Update a storage source."""
    result = await db.execute(
        select(StorageSource)
        .where(StorageSource.id == source_id)
        .where(StorageSource.user_id == user.id)
    )
    source = result.scalar_one_or_none()

    if not source:
        raise HTTPException(status_code=404, detail="Source not found")

    if update_data.name is not None:
        source.name = update_data.name
    if update_data.is_active is not None:
        source.is_active = update_data.is_active

    await db.commit()
    await db.refresh(source)

    return StorageSourceResponse(
        id=str(source.id),
        name=source.name,
        storage_type=source.storage_type.value,
        root_path=source.root_path,
        is_active=source.is_active,
        last_sync_at=source.last_sync_at,
        total_files=source.total_files,
        total_size_bytes=source.total_size_bytes,
        created_at=source.created_at
    )


@router.delete("/{source_id}")
async def delete_source(
    source_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Delete a storage source and all its indexed files."""
    result = await db.execute(
        select(StorageSource)
        .where(StorageSource.id == source_id)
        .where(StorageSource.user_id == user.id)
    )
    source = result.scalar_one_or_none()

    if not source:
        raise HTTPException(status_code=404, detail="Source not found")

    await db.delete(source)
    await db.commit()

    return {"status": "deleted", "id": source_id}


@router.post("/{source_id}/sync")
async def trigger_sync(
    source_id: str,
    full_sync: bool = False,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Trigger a sync for a storage source."""
    result = await db.execute(
        select(StorageSource)
        .where(StorageSource.id == source_id)
        .where(StorageSource.user_id == user.id)
    )
    source = result.scalar_one_or_none()

    if not source:
        raise HTTPException(status_code=404, detail="Source not found")

    # Queue sync task
    from ...workers.tasks import sync_storage_source
    task = sync_storage_source.delay(str(source.id), full_sync=full_sync)

    return {
        "status": "queued",
        "task_id": task.id,
        "source_id": source_id,
        "full_sync": full_sync
    }


# OAuth endpoints for cloud providers

@router.get("/oauth/onedrive/start", response_model=OAuthStartResponse)
async def onedrive_oauth_start(
    user: User = Depends(get_current_user)
):
    """Start OneDrive OAuth flow."""
    from ...services.storage.onedrive import OneDriveService
    service = OneDriveService()
    auth_url, state = service.get_auth_url(str(user.id))
    return OAuthStartResponse(auth_url=auth_url, state=state)


@router.post("/oauth/onedrive/callback")
async def onedrive_oauth_callback(
    callback_data: OAuthCallbackRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Complete OneDrive OAuth flow."""
    from ...services.storage.onedrive import OneDriveService

    service = OneDriveService()
    tokens = await service.exchange_code(callback_data.code)

    if not tokens:
        raise HTTPException(status_code=400, detail="Failed to exchange code")

    # Get user info
    user_info = await service.get_user_info(tokens["access_token"])

    # Create storage source
    source = StorageSource(
        user_id=user.id,
        name=f"OneDrive ({user_info.get('displayName', 'Personal')})",
        storage_type=StorageType.ONEDRIVE,
        credentials=tokens,
    )
    db.add(source)
    await db.commit()
    await db.refresh(source)

    return {"status": "connected", "source_id": str(source.id)}


@router.get("/oauth/gdrive/start", response_model=OAuthStartResponse)
async def gdrive_oauth_start(
    user: User = Depends(get_current_user)
):
    """Start Google Drive OAuth flow."""
    from ...services.storage.google_drive import GoogleDriveService
    service = GoogleDriveService()
    auth_url, state = service.get_auth_url(str(user.id))
    return OAuthStartResponse(auth_url=auth_url, state=state)


@router.post("/oauth/gdrive/callback")
async def gdrive_oauth_callback(
    callback_data: OAuthCallbackRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Complete Google Drive OAuth flow."""
    from ...services.storage.google_drive import GoogleDriveService

    service = GoogleDriveService()
    tokens = await service.exchange_code(callback_data.code)

    if not tokens:
        raise HTTPException(status_code=400, detail="Failed to exchange code")

    # Get user info
    user_info = await service.get_user_info(tokens["access_token"])

    # Create storage source
    source = StorageSource(
        user_id=user.id,
        name=f"Google Drive ({user_info.get('email', 'Account')})",
        storage_type=StorageType.GOOGLE_DRIVE,
        credentials=tokens,
    )
    db.add(source)
    await db.commit()
    await db.refresh(source)

    return {"status": "connected", "source_id": str(source.id)}


@router.post("/idrive")
async def add_idrive_source(
    name: str,
    access_key: str,
    secret_key: str,
    endpoint: str,
    bucket: Optional[str] = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Add iDrive (S3-compatible) storage source."""
    source = StorageSource(
        user_id=user.id,
        name=name,
        storage_type=StorageType.IDRIVE,
        credentials={
            "access_key": access_key,
            "secret_key": secret_key,
            "endpoint": endpoint,
            "bucket": bucket,
        },
    )
    db.add(source)
    await db.commit()
    await db.refresh(source)

    return {"status": "connected", "source_id": str(source.id)}
