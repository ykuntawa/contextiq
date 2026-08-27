"""Role catalog routes — tenant-scoped list of valid User.role / TransitionRule.approver_role values."""
from sqlalchemy import select

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.auth import CurrentUser, get_tenant_id, require_admin
from app.db import AsyncSession, get_session
from app.models import Role

router = APIRouter(prefix="/roles", tags=["roles"])


class RoleCreate(BaseModel):
    """Add a custom role to this tenant's catalog."""
    name: str
    description: str | None = None


class RoleResponse(BaseModel):
    """Role response."""
    id: int
    tenant_id: int
    name: str
    description: str | None

    class Config:
        from_attributes = True


@router.get("", response_model=list[RoleResponse])
async def list_roles(
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    List this tenant's Role catalog — feeds role pickers wherever a role
    string is assigned (user creation, TransitionRule.approver_role). Open
    to any authenticated user of the tenant, not Admin-gated — read-only.
    """
    result = await session.execute(select(Role).where(Role.tenant_id == tenant_id))
    return result.scalars().all()


@router.post("", response_model=RoleResponse, status_code=status.HTTP_201_CREATED)
async def create_role(
    request: RoleCreate,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
    current_user: CurrentUser = Depends(require_admin),
):
    """Add a custom role to this tenant's catalog. Admin-only."""
    existing = await session.execute(
        select(Role).where(Role.tenant_id == tenant_id, Role.name == request.name)
    )
    if existing.scalar() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Role {request.name!r} already exists for this tenant",
        )

    role = Role(tenant_id=tenant_id, name=request.name, description=request.description)
    session.add(role)
    await session.commit()
    await session.refresh(role)
    return role
