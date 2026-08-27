"""User management routes — Admin-only create/role-assignment, tenant-scoped listing."""
from sqlalchemy import select

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.auth import CurrentUser, get_tenant_id, hash_password, require_admin
from app.db import AsyncSession, get_session
from app.models import Role, User

router = APIRouter(prefix="/users", tags=["users"])


async def _validate_role_or_400(session: AsyncSession, tenant_id: int, role: str) -> None:
    """Check role exists in this tenant's Role catalog (app/api/roles.py), or 400."""
    result = await session.execute(
        select(Role).where(Role.tenant_id == tenant_id, Role.name == role)
    )
    if result.scalar() is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{role!r} is not a valid role for this tenant — see GET /roles",
        )


class UserCreate(BaseModel):
    """Create a user directly (manual source) — no external directory wired up yet."""
    email: str
    password: str
    role: str


class UserRoleUpdate(BaseModel):
    """Reassign a user's role."""
    role: str


class UserPasswordUpdate(BaseModel):
    """Admin-driven password reset — no old-password confirmation (this isn't self-service)."""
    password: str


class UserResponse(BaseModel):
    """User response — never includes password_hash."""
    id: int
    tenant_id: int
    email: str
    role: str
    source: str

    class Config:
        from_attributes = True


@router.get("", response_model=list[UserResponse])
async def list_users(
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """List users for the current tenant. Open to any authenticated user (read-only directory listing)."""
    result = await session.execute(select(User).where(User.tenant_id == tenant_id))
    return result.scalars().all()


@router.post("", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def create_user(
    request: UserCreate,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
    current_user: CurrentUser = Depends(require_admin),
):
    """
    Create a user in the current tenant. Admin-only. role must match this
    tenant's Role catalog (see GET /roles) — validated at the API layer,
    not a DB FK (see User.role docstring). source is always "manual" here;
    "directory_sync" is reserved for a future directory integration.
    """
    await _validate_role_or_400(session, tenant_id, request.role)

    existing = await session.execute(
        select(User).where(User.tenant_id == tenant_id, User.email == request.email)
    )
    if existing.scalar() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"A user with email {request.email!r} already exists in this tenant",
        )

    user = User(
        tenant_id=tenant_id,
        email=request.email,
        password_hash=hash_password(request.password),
        role=request.role,
        source="manual",
    )
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user


@router.patch("/{user_id}/role", response_model=UserResponse)
async def update_user_role(
    user_id: int,
    request: UserRoleUpdate,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
    current_user: CurrentUser = Depends(require_admin),
):
    """
    Reassign a user's role. Admin-only. Takes effect at the user's next
    login, not immediately — role is baked into the JWT at login and never
    re-checked against the DB mid-session (see User.role docstring).
    """
    await _validate_role_or_400(session, tenant_id, request.role)

    result = await session.execute(
        select(User).where(User.id == user_id, User.tenant_id == tenant_id)
    )
    user = result.scalar()
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    user.role = request.role
    await session.commit()
    await session.refresh(user)
    return user


@router.patch("/{user_id}/password", response_model=UserResponse)
async def update_user_password(
    user_id: int,
    request: UserPasswordUpdate,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
    current_user: CurrentUser = Depends(require_admin),
):
    """
    Admin-driven password reset for a user in this tenant — e.g. setting up
    demo accounts. Not self-service (no old-password check); a user changing
    their own password is a separate, not-yet-built flow.
    """
    result = await session.execute(
        select(User).where(User.id == user_id, User.tenant_id == tenant_id)
    )
    user = result.scalar()
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    user.password_hash = hash_password(request.password)
    await session.commit()
    await session.refresh(user)
    return user
