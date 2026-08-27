"""Authentication utilities for JWT and password hashing."""
from datetime import datetime, timedelta
from typing import Optional

from jose import JWTError, jwt
from passlib.context import CryptContext
from pydantic import BaseModel
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import settings

# Password hashing context
pwd_context = CryptContext(schemes=["argon2"], deprecated="auto")

# HTTP Bearer security scheme — auto_error disabled so a missing header
# also resolves to our 401 below, instead of FastAPI's default 403.
security = HTTPBearer(auto_error=False)

# JWT configuration
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 1440  # 24 hours


class TokenData(BaseModel):
    """Data contained in a JWT token."""
    user_id: int
    email: str
    tenant_id: int
    role: str


class TokenResponse(BaseModel):
    """Response model for login."""
    access_token: str
    token_type: str
    user_id: int
    email: str
    tenant_id: int


class CurrentUser(BaseModel):
    """Current authenticated user."""
    user_id: int
    email: str
    tenant_id: int
    role: str


def hash_password(password: str) -> str:
    """Hash a plaintext password."""
    return pwd_context.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plaintext password against a hash."""
    return pwd_context.verify(plain_password, hashed_password)


def create_access_token(
    user_id: int, email: str, tenant_id: int, role: str, expires_delta: Optional[timedelta] = None
) -> str:
    """Create a JWT access token."""
    if expires_delta is None:
        expires_delta = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)

    expire = datetime.utcnow() + expires_delta
    to_encode = {
        "user_id": user_id,
        "email": email,
        "tenant_id": tenant_id,
        "role": role,
        "exp": expire,
    }
    encoded_jwt = jwt.encode(to_encode, settings.secret_key, algorithm=ALGORITHM)
    return encoded_jwt


def decode_token(token: str) -> Optional[TokenData]:
    """Decode and validate a JWT token."""
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[ALGORITHM])
        user_id = payload.get("user_id")
        email = payload.get("email")
        tenant_id = payload.get("tenant_id")
        role = payload.get("role")

        if user_id is None or email is None or tenant_id is None:
            return None

        return TokenData(user_id=user_id, email=email, tenant_id=tenant_id, role=role)
    except JWTError:
        return None


async def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
) -> CurrentUser:
    """
    Dependency: validate JWT token and return current user.
    Raises HTTPException with 401 if the token is missing, invalid, or expired.
    """
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = credentials.credentials
    token_data = decode_token(token)

    if token_data is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    return CurrentUser(
        user_id=token_data.user_id,
        email=token_data.email,
        tenant_id=token_data.tenant_id,
        role=token_data.role,
    )


async def get_tenant_id(current_user: CurrentUser = Depends(get_current_user)) -> int:
    """
    Dependency: extract and return the tenant_id from the current user's token.
    Must be used to scope all tenant-specific database queries.
    """
    return current_user.tenant_id


async def require_admin(current_user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    """
    Dependency: raise 403 unless the caller's role is "Admin". Gates
    user/role management endpoints (app/api/users.py, app/api/roles.py).
    Checks the role baked into the JWT, same as every other role check in
    this app — not a live DB lookup (see User.role docstring).
    """
    if current_user.role != "Admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required")
    return current_user
