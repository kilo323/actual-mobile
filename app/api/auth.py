from fastapi import APIRouter, Depends, HTTPException, status, Response
from sqlmodel import Session
from datetime import timedelta
from app.api.deps import get_current_user, get_session
from app.services.auth_service import (
    authenticate_user,
    create_access_token,
    create_refresh_token,
    verify_token,
    create_user,
    save_actual_credentials,
    get_actual_credentials,
    decrypt_actual_password,
)
from app.schemas import (
    UserCreate,
    UserResponse,
    LoginRequest,
    Token,
    RefreshRequest,
    ActualCredentialsCreate,
    ActualCredentialsUpdate,
    ActualCredentialsResponse,
)
from app.models import User

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def register(user_data: UserCreate, session: Session = Depends(get_session)):
    """Register a new user (admin only in production)."""
    # Check if user exists
    from app.services.auth_service import get_user_by_email
    existing = get_user_by_email(user_data.email)
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email already registered"
        )
    
    user = create_user(
        email=user_data.email,
        password=user_data.password,
        full_name=user_data.full_name,
    )
    return user


@router.post("/login", response_model=Token)
def login(credentials: LoginRequest, response: Response):
    """Login and return JWT tokens."""
    user = authenticate_user(credentials.email, credentials.password)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    access_token = create_access_token(
        {"sub": str(user.id), "email": user.email},
        expires_delta=timedelta(minutes=30)
    )
    refresh_token = create_refresh_token({"sub": str(user.id), "email": user.email})
    
    # Set secure HTTP-only cookies
    response.set_cookie(
        key="access_token",
        value=access_token,
        httponly=True,
        secure=False,  # Set to True in production with HTTPS
        samesite="lax",
        max_age=30 * 60,  # 30 minutes
    )
    response.set_cookie(
        key="refresh_token",
        value=refresh_token,
        httponly=True,
        secure=False,
        samesite="lax",
        max_age=7 * 24 * 60 * 60,  # 7 days
    )
    
    return Token(
        access_token=access_token,
        refresh_token=refresh_token,
    )


@router.post("/refresh", response_model=Token)
def refresh_token(refresh_data: RefreshRequest, response: Response):
    """Refresh access token using refresh token."""
    payload = verify_token(refresh_data.refresh_token, "refresh")
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token",
        )
    
    user_id = int(payload.get("sub", 0))
    from app.services.auth_service import get_user_by_id
    user = get_user_by_id(user_id)
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or inactive",
        )
    
    access_token = create_access_token(
        {"sub": str(user.id), "email": user.email},
        expires_delta=timedelta(minutes=30)
    )
    new_refresh_token = create_refresh_token({"sub": str(user.id), "email": user.email})
    
    response.set_cookie(
        key="access_token",
        value=access_token,
        httponly=True,
        secure=False,
        samesite="lax",
        max_age=30 * 60,
    )
    response.set_cookie(
        key="refresh_token",
        value=new_refresh_token,
        httponly=True,
        secure=False,
        samesite="lax",
        max_age=7 * 24 * 60 * 60,
    )
    
    return Token(
        access_token=access_token,
        refresh_token=new_refresh_token,
    )


@router.post("/logout")
def logout(response: Response):
    """Logout by clearing cookies."""
    response.delete_cookie("access_token")
    response.delete_cookie("refresh_token")
    return {"message": "Logged out successfully"}


@router.get("/me", response_model=UserResponse)
def get_current_user_info(current_user: User = Depends(get_current_user)):
    """Get current user info."""
    return current_user


@router.post("/actual-credentials", response_model=ActualCredentialsResponse)
def save_actual_creds(
    creds: ActualCredentialsCreate,
    current_user: User = Depends(get_current_user)
):
    """Save Actual Budget API credentials."""
    saved = save_actual_credentials(
        user_id=current_user.id,
        actual_url=creds.actual_url,
        password=creds.password,
        budget_id=creds.budget_id,
    )
    return saved


@router.get("/actual-credentials", response_model=ActualCredentialsResponse)
def get_actual_creds_info(current_user: User = Depends(get_current_user)):
    """Get Actual connection status (without password)."""
    creds = get_actual_credentials(current_user.id)
    if not creds:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No Actual credentials configured"
        )
    return creds


@router.delete("/actual-credentials")
def delete_actual_creds(current_user: User = Depends(get_current_user)):
    """Delete Actual credentials."""
    from app.database import session_scope
    from app.models import ActualCredentials
    from sqlmodel import select
    
    with session_scope() as session:
        creds = session.exec(
            select(ActualCredentials).where(ActualCredentials.user_id == current_user.id)
        ).first()
        if creds:
            session.delete(creds)
            session.commit()
    
    return {"message": "Actual credentials deleted"}
