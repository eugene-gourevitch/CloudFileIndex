"""Authentication routes."""

from datetime import timedelta
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from pydantic import BaseModel, EmailStr

from ...core.database import get_db
from ...core.security import (
    verify_password, get_password_hash, create_access_token,
    generate_api_key
)
from ...core.config import get_settings
from ...models.user import User
from ...models.file_index import Device

router = APIRouter(prefix="/auth", tags=["auth"])
settings = get_settings()


class UserCreate(BaseModel):
    email: EmailStr
    password: str
    full_name: Optional[str] = None


class UserResponse(BaseModel):
    id: str
    email: str
    full_name: Optional[str]
    is_active: bool

    class Config:
        from_attributes = True


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class DeviceRegister(BaseModel):
    name: str
    hostname: Optional[str] = None
    platform: Optional[str] = None


class DeviceResponse(BaseModel):
    id: str
    name: str
    api_key: str  # Only returned once on creation


@router.post("/register", response_model=UserResponse)
async def register(user_data: UserCreate, db: AsyncSession = Depends(get_db)):
    """Register a new user."""
    # Check if email exists
    result = await db.execute(select(User).where(User.email == user_data.email))
    if result.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email already registered"
        )

    # Create user
    user = User(
        email=user_data.email,
        hashed_password=get_password_hash(user_data.password),
        full_name=user_data.full_name,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)

    return UserResponse(
        id=str(user.id),
        email=user.email,
        full_name=user.full_name,
        is_active=user.is_active
    )


@router.post("/login", response_model=Token)
async def login(
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: AsyncSession = Depends(get_db)
):
    """Login and get access token."""
    result = await db.execute(select(User).where(User.email == form_data.username))
    user = result.scalar_one_or_none()

    if not user or not verify_password(form_data.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Inactive user"
        )

    access_token = create_access_token(
        data={"sub": str(user.id)},
        expires_delta=timedelta(minutes=settings.access_token_expire_minutes)
    )

    return Token(access_token=access_token)


@router.post("/device", response_model=DeviceResponse)
async def register_device(
    device_data: DeviceRegister,
    user: User = Depends(get_db),  # Will be replaced with actual user dep
    db: AsyncSession = Depends(get_db)
):
    """Register a new device and get API key."""
    from ..deps import get_current_user

    # Generate API key
    api_key, api_key_hash = generate_api_key()

    device = Device(
        user_id=user.id,
        name=device_data.name,
        hostname=device_data.hostname,
        platform=device_data.platform,
        api_key_hash=api_key_hash,
    )
    db.add(device)
    await db.commit()
    await db.refresh(device)

    return DeviceResponse(
        id=str(device.id),
        name=device.name,
        api_key=api_key  # Return key only once!
    )
