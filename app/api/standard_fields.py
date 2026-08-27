"""StandardField catalog routes — the reusable field library config UIs pick from."""
from sqlalchemy import select

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel

from app.auth import get_tenant_id
from app.db import AsyncSession, get_session
from app.models import StandardField

router = APIRouter(prefix="/standard-fields", tags=["standard-fields"])


class StandardFieldCreate(BaseModel):
    """Add a field to the tenant's StandardField catalog."""
    name: str
    field_type: str
    description: str | None = None


class StandardFieldResponse(BaseModel):
    """Standard field response."""
    id: int
    tenant_id: int
    name: str
    field_type: str
    description: str | None

    class Config:
        from_attributes = True


@router.get("", response_model=list[StandardFieldResponse])
async def list_standard_fields(
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """List the tenant's StandardField catalog — the picker source for the config UI."""
    result = await session.execute(
        select(StandardField).where(StandardField.tenant_id == tenant_id)
    )
    return result.scalars().all()


@router.post("", response_model=StandardFieldResponse, status_code=status.HTTP_201_CREATED)
async def create_standard_field(
    request: StandardFieldCreate,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """Add a field to the tenant's StandardField catalog."""
    standard_field = StandardField(
        tenant_id=tenant_id,
        name=request.name,
        field_type=request.field_type,
        description=request.description,
    )
    session.add(standard_field)
    await session.commit()
    await session.refresh(standard_field)

    return standard_field
