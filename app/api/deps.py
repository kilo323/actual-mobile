from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlmodel import Session
from typing import Optional
from app.database import get_session
from app.services.auth_service import verify_token, get_user_by_id
from app.services.actual_client import ActualClient
from app.config import get_settings

settings = get_settings()

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")


async def get_current_user(
    token: str = Depends(oauth2_scheme),
    session: Session = Depends(get_session)
):
    """Get current authenticated user from JWT token."""
    payload = verify_token(token, "access")
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    user_id = int(payload.get("sub", 0))
    user = get_user_by_id(user_id)
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or inactive",
        )
    
    return user


async def get_optional_user(
    token: Optional[str] = Depends(oauth2_scheme),
    session: Session = Depends(get_session)
):
    """Get current user if token provided, otherwise None."""
    if not token:
        return None
    try:
        return await get_current_user(token, session)
    except HTTPException:
        return None


def get_actual_client(user_id: int) -> ActualClient:
    """Get Actual API client for user."""
    return ActualClient(user_id)


def get_settings_dep():
    return get_settings()
