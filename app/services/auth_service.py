from datetime import datetime, timedelta
from typing import Optional
from jose import jwt, JWTError
from passlib.context import CryptContext
from sqlmodel import Session, select
from app.models import User, ActualCredentials
from app.config import get_settings
from app.database import engine
import secrets

settings = get_settings()

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)


def get_password_hash(password: str) -> str:
    return pwd_context.hash(password)


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.utcnow() + expires_delta
    else:
        expire = datetime.utcnow() + timedelta(minutes=settings.access_token_expire_minutes)
    to_encode.update({"exp": expire, "type": "access"})
    return jwt.encode(to_encode, settings.secret_key, algorithm=settings.algorithm)


def create_refresh_token(data: dict) -> str:
    to_encode = data.copy()
    expire = datetime.utcnow() + timedelta(days=settings.refresh_token_expire_days)
    to_encode.update({"exp": expire, "type": "refresh"})
    return jwt.encode(to_encode, settings.secret_key, algorithm=settings.algorithm)


def verify_token(token: str, token_type: str = "access") -> Optional[dict]:
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm])
        if payload.get("type") != token_type:
            return None
        return payload
    except JWTError:
        return None


def get_user_by_email(email: str) -> Optional[User]:
    with Session(engine) as session:
        statement = select(User).where(User.email == email)
        return session.exec(statement).first()


def get_user_by_id(user_id: int) -> Optional[User]:
    with Session(engine) as session:
        return session.get(User, user_id)


def create_user(email: str, password: str, full_name: Optional[str] = None) -> User:
    with Session(engine) as session:
        user = User(
            email=email,
            hashed_password=get_password_hash(password),
            full_name=full_name,
        )
        session.add(user)
        session.commit()
        session.refresh(user)
        return user


def authenticate_user(email: str, password: str) -> Optional[User]:
    user = get_user_by_email(email)
    if not user:
        return None
    if not verify_password(password, user.hashed_password):
        return None
    return user


def create_tokens(user: User) -> tuple[str, str]:
    access_token = create_access_token({"sub": str(user.id), "email": user.email})
    refresh_token = create_refresh_token({"sub": str(user.id), "email": user.email})
    return access_token, refresh_token


def save_actual_credentials(user_id: int, actual_url: str, password: str, budget_id: str | None = None) -> ActualCredentials:
    """Save encrypted Actual credentials."""
    from cryptography.fernet import Fernet
    
    # Generate or load encryption key from secret_key
    # Fernet key must be 32 url-safe base64-encoded bytes
    key = settings.secret_key[:32].ljust(32, "=").encode()[:32]
    import base64
    fernet_key = base64.urlsafe_b64encode(key)
    f = Fernet(fernet_key)
    encrypted_password = f.encrypt(password.encode()).decode()
    
    with Session(engine) as session:
        creds = session.exec(
            select(ActualCredentials).where(ActualCredentials.user_id == user_id)
        ).first()
        
        if creds:
            creds.actual_url = actual_url
            creds.encrypted_password = encrypted_password
            if budget_id is not None:
                creds.budget_id = budget_id or None
            creds.sync_enabled = True
        else:
            creds = ActualCredentials(
                user_id=user_id,
                actual_url=actual_url,
                encrypted_password=encrypted_password,
                budget_id=budget_id or None,
            )
            session.add(creds)
        
        session.commit()
        session.refresh(creds)
        return creds


def get_actual_credentials(user_id: int) -> Optional[ActualCredentials]:
    with Session(engine) as session:
        return session.exec(
            select(ActualCredentials).where(ActualCredentials.user_id == user_id)
        ).first()


def decrypt_actual_password(encrypted_password: str) -> str:
    from cryptography.fernet import Fernet
    import base64
    key = settings.secret_key[:32].ljust(32, "=").encode()[:32]
    fernet_key = base64.urlsafe_b64encode(key)
    f = Fernet(fernet_key)
    return f.decrypt(encrypted_password.encode()).decode()
