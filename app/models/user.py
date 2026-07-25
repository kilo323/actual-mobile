from sqlmodel import SQLModel, Field, Relationship
from datetime import datetime
from typing import Optional
import sqlalchemy as sa


class User(SQLModel, table=True):
    __tablename__ = "user"
    
    id: Optional[int] = Field(default=None, primary_key=True)
    email: str = Field(unique=True, index=True)
    hashed_password: str
    full_name: Optional[str] = None
    is_active: bool = True
    is_superuser: bool = False
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column_kwargs={"onupdate": datetime.utcnow}
    )
    
    actual_credentials: Optional["ActualCredentials"] = Relationship(
        back_populates="user",
        sa_relationship_kwargs={"uselist": False}
    )


class ActualCredentials(SQLModel, table=True):
    __tablename__ = "actual_credentials"
    
    id: Optional[int] = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", unique=True)
    actual_url: str
    encrypted_password: str  # Encrypted Actual password
    budget_id: Optional[str] = None  # Actual Budget file ID to sync
    sync_enabled: bool = True
    last_sync_at: Optional[datetime] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)
    
    user: User = Relationship(back_populates="actual_credentials")
