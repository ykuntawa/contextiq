"""Tenant LLM configuration routes (BYOK)."""
from sqlalchemy import select

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, model_validator

from app.auth import get_tenant_id
from app.crypto import decrypt, encrypt
from app.db import AsyncSession, get_session
from app.models import TenantLLMConfig

router = APIRouter(prefix="/llm-config", tags=["llm-config"])

# "ollama" is local/self-hosted, free, no API key — matches CLAUDE.md's
# open-source-by-default stack. "anthropic"/"openai" are hosted, BYOK.
SUPPORTED_PROVIDERS = {"anthropic", "openai", "ollama"}
_PROVIDERS_REQUIRING_API_KEY = {"anthropic", "openai"}


class TenantLLMConfigCreate(BaseModel):
    """
    Set the tenant's BYOK LLM config. api_key is write-only — never returned.
    Required for hosted providers (anthropic/openai); omitted for local
    providers (ollama). base_url is only meaningful for ollama — the local
    server's address, defaults to http://localhost:11434 if not given.

    max_output_tokens/max_citations are safety knobs for the Insight-
    generation call specifically (see TenantLLMConfig's docstring for why
    they're scoped there and not to extraction) — both None (unset) falls
    back to each provider's own built-in default. Bounded here, not just
    "any int": too low and a real Insight response would get truncated
    (max_output_tokens) or a legitimate multi-citation claim couldn't be
    fully grounded (max_citations); too high defeats the point of a cap.
    """
    provider: str
    model: str
    api_key: str | None = None
    base_url: str | None = None
    max_output_tokens: int | None = Field(default=None, ge=200, le=8000)
    max_citations: int | None = Field(default=None, ge=2, le=20)

    @model_validator(mode="after")
    def _require_api_key_for_hosted_providers(self):
        if self.provider in _PROVIDERS_REQUIRING_API_KEY and not self.api_key:
            raise ValueError(f"api_key is required for provider {self.provider!r}")
        return self


class TenantLLMConfigResponse(BaseModel):
    """
    LLM config response — never includes the raw or encrypted API key.
    api_key_last_4 lets the UI confirm a key is set without exposing it;
    None when the provider doesn't use a key (ollama).
    """
    id: int
    tenant_id: int
    provider: str
    model: str
    api_key_last_4: str | None
    base_url: str | None
    max_output_tokens: int | None
    max_citations: int | None

    class Config:
        from_attributes = True


def _to_response(config: TenantLLMConfig, raw_api_key: str | None = None) -> dict:
    """Build a response dict, deriving the masked last-4 from whatever plaintext is on hand."""
    last_4 = raw_api_key[-4:] if raw_api_key else None
    return {
        "id": config.id,
        "tenant_id": config.tenant_id,
        "provider": config.provider,
        "model": config.model,
        "api_key_last_4": last_4,
        "base_url": config.base_url,
        "max_output_tokens": config.max_output_tokens,
        "max_citations": config.max_citations,
    }


@router.put("", response_model=TenantLLMConfigResponse)
async def set_llm_config(
    request: TenantLLMConfigCreate,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Create or replace the tenant's BYOK LLM config. The API key (if any) is
    encrypted before storage (app/crypto.py) and never persisted or
    returned in plaintext.
    """
    if request.provider not in SUPPORTED_PROVIDERS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported provider {request.provider!r}. Supported: {sorted(SUPPORTED_PROVIDERS)}",
        )

    result = await session.execute(
        select(TenantLLMConfig).where(TenantLLMConfig.tenant_id == tenant_id)
    )
    config = result.scalar()

    encrypted_key = encrypt(request.api_key) if request.api_key else None

    if config is None:
        config = TenantLLMConfig(
            tenant_id=tenant_id,
            provider=request.provider,
            model=request.model,
            api_key_encrypted=encrypted_key,
            base_url=request.base_url,
            max_output_tokens=request.max_output_tokens,
            max_citations=request.max_citations,
        )
        session.add(config)
    else:
        config.provider = request.provider
        config.model = request.model
        config.api_key_encrypted = encrypted_key
        config.base_url = request.base_url
        config.max_output_tokens = request.max_output_tokens
        config.max_citations = request.max_citations

    await session.commit()
    await session.refresh(config)

    return _to_response(config, raw_api_key=request.api_key)


@router.get("", response_model=TenantLLMConfigResponse)
async def get_llm_config(
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """Get the tenant's LLM config. Never returns the raw or encrypted key — last 4 chars only."""
    result = await session.execute(
        select(TenantLLMConfig).where(TenantLLMConfig.tenant_id == tenant_id)
    )
    config = result.scalar()
    if config is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No LLM config set for this tenant")

    # Decrypt only transiently, in-memory, to derive the last-4 mask — never
    # returned or logged in full. None for key-less providers (ollama).
    raw_api_key = decrypt(config.api_key_encrypted) if config.api_key_encrypted else None
    return _to_response(config, raw_api_key=raw_api_key)
