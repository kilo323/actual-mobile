from sqlmodel import SQLModel, Field, Relationship
from datetime import datetime, date
from typing import Optional, List


class Account(SQLModel, table=True):
    __tablename__ = "account"
    
    id: Optional[int] = Field(default=None, primary_key=True)
    actual_id: str = Field(unique=True, index=True)
    name: str
    type: str  # checking, savings, credit, investment, etc.
    currency: str = "USD"
    balance: int = 0  # Stored in cents
    closed: bool = False
    off_budget: bool = False
    sort_order: int = 0
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column_kwargs={"onupdate": datetime.utcnow}
    )
    
    transactions: List["Transaction"] = Relationship(back_populates="account")


class CategoryGroup(SQLModel, table=True):
    __tablename__ = "category_group"
    
    id: Optional[int] = Field(default=None, primary_key=True)
    actual_id: str = Field(unique=True, index=True)
    name: str
    is_income: bool = False
    sort_order: int = 0
    hidden: bool = False
    created_at: datetime = Field(default_factory=datetime.utcnow)
    
    categories: List["Category"] = Relationship(back_populates="group")


class Category(SQLModel, table=True):
    __tablename__ = "category"
    
    id: Optional[int] = Field(default=None, primary_key=True)
    actual_id: str = Field(unique=True, index=True)
    group_id: int = Field(foreign_key="category_group.id")
    name: str
    is_income: bool = False
    hidden: bool = False
    sort_order: int = 0
    created_at: datetime = Field(default_factory=datetime.utcnow)
    
    group: CategoryGroup = Relationship(back_populates="categories")
    transactions: List["Transaction"] = Relationship(back_populates="category")
    budget_items: List["BudgetItem"] = Relationship(back_populates="category")


class Budget(SQLModel, table=True):
    __tablename__ = "budget"
    
    id: Optional[int] = Field(default=None, primary_key=True)
    actual_id: str = Field(unique=True, index=True)
    name: str
    month: str  # YYYY-MM format
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column_kwargs={"onupdate": datetime.utcnow}
    )
    
    items: List["BudgetItem"] = Relationship(back_populates="budget")


class BudgetItem(SQLModel, table=True):
    __tablename__ = "budget_item"
    
    id: Optional[int] = Field(default=None, primary_key=True)
    budget_id: int = Field(foreign_key="budget.id")
    category_id: int = Field(foreign_key="category.id")
    budgeted: int = 0  # cents
    spent: int = 0     # cents
    
    budget: Budget = Relationship(back_populates="items")
    category: Category = Relationship(back_populates="budget_items")


class Transaction(SQLModel, table=True):
    __tablename__ = "transaction"
    
    id: Optional[int] = Field(default=None, primary_key=True)
    actual_id: str = Field(unique=True, index=True)
    account_id: int = Field(foreign_key="account.id")
    category_id: Optional[int] = Field(default=None, foreign_key="category.id")
    payee_name: Optional[str] = None
    notes: Optional[str] = None
    amount: int  # cents, negative for outflow
    date: date
    cleared: str = "uncleared"  # cleared, uncleared, reconciled
    pending: bool = False
    transfer_id: Optional[str] = None
    import_id: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column_kwargs={"onupdate": datetime.utcnow}
    )
    
    account: Account = Relationship(back_populates="transactions")
    category: Optional[Category] = Relationship(back_populates="transactions")
