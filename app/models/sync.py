from sqlmodel import SQLModel, Field
from datetime import datetime
from typing import Optional, Dict, Any
import sqlalchemy as sa


class SyncLog(SQLModel, table=True):
    __tablename__ = "sync_log"
    
    id: Optional[int] = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    action: str  # full_sync, incremental_sync
    status: str = "running"  # running, success, failed
    accounts_synced: int = 0
    category_groups_synced: int = 0
    categories_synced: int = 0
    transactions_synced: int = 0
    budgets_synced: int = 0
    error: Optional[str] = None
    started_at: datetime = Field(default_factory=datetime.utcnow)
    completed_at: Optional[datetime] = None


class OfflineMutation(SQLModel, table=True):
    __tablename__ = "offline_mutation"
    
    id: Optional[int] = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    entity_type: str
    entity_id: Optional[str] = None
    action: str  # create, update, delete
    payload: Dict[str, Any] = Field(default_factory=dict, sa_column=sa.Column(sa.JSON))
    created_at: datetime = Field(default_factory=datetime.utcnow)
    synced_at: Optional[datetime] = None
