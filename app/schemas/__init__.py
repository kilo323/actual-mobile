from pydantic import BaseModel, EmailStr, Field
from datetime import datetime
from typing import Optional, List
from decimal import Decimal


# Auth Schemas
class UserBase(BaseModel):
    email: EmailStr
    full_name: Optional[str] = None


class UserCreate(UserBase):
    password: str = Field(min_length=8)


class UserUpdate(BaseModel):
    full_name: Optional[str] = None
    is_active: Optional[bool] = None


class UserResponse(UserBase):
    id: int
    is_active: bool
    is_superuser: bool
    created_at: datetime
    
    class Config:
        from_attributes = True


class Token(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class TokenPayload(BaseModel):
    sub: int
    exp: int
    type: str


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class RefreshRequest(BaseModel):
    refresh_token: str


# Actual Credentials
class ActualCredentialsBase(BaseModel):
    actual_url: str


class ActualCredentialsCreate(ActualCredentialsBase):
    password: str
    budget_id: Optional[str] = None


class ActualCredentialsUpdate(BaseModel):
    actual_url: Optional[str] = None
    password: Optional[str] = None
    budget_id: Optional[str] = None
    sync_enabled: Optional[bool] = None


class ActualCredentialsResponse(ActualCredentialsBase):
    id: int
    budget_id: Optional[str] = None
    sync_enabled: bool
    last_sync_at: Optional[datetime]
    created_at: datetime
    
    class Config:
        from_attributes = True


# Transaction Schemas
class TransactionBase(BaseModel):
    account_id: int
    category_id: Optional[int] = None
    payee_name: Optional[str] = None
    notes: Optional[str] = None
    amount: int  # cents
    date: datetime
    cleared: str = "uncleared"
    pending: bool = False
    transfer_id: Optional[str] = None
    import_id: Optional[str] = None


class TransactionCreate(TransactionBase):
    actual_id: str


class TransactionUpdate(BaseModel):
    category_id: Optional[int] = None
    payee_name: Optional[str] = None
    notes: Optional[str] = None
    amount: Optional[int] = None
    date: Optional[datetime] = None
    cleared: Optional[str] = None
    pending: Optional[bool] = None


class TransactionResponse(TransactionBase):
    id: int
    actual_id: str
    created_at: datetime
    updated_at: datetime
    category_name: Optional[str] = None
    category_group_name: Optional[str] = None
    account_name: Optional[str] = None
    
    class Config:
        from_attributes = True


class TransactionListResponse(BaseModel):
    transactions: List[TransactionResponse]
    total: int
    page: int
    page_size: int
    total_pages: int


class BulkCategorizeRequest(BaseModel):
    transaction_ids: List[int]
    category_id: int


# Account Schemas
class AccountBase(BaseModel):
    actual_id: str
    name: str
    type: str
    currency: str = "USD"
    balance: int = 0
    closed: bool = False
    off_budget: bool = False
    sort_order: int = 0


class AccountCreate(AccountBase):
    pass


class AccountUpdate(BaseModel):
    name: Optional[str] = None
    type: Optional[str] = None
    currency: Optional[str] = None
    balance: Optional[int] = None
    closed: Optional[bool] = None
    off_budget: Optional[bool] = None
    sort_order: Optional[int] = None


class AccountResponse(AccountBase):
    id: int
    created_at: datetime
    updated_at: datetime
    
    class Config:
        from_attributes = True


# Category Schemas
class CategoryGroupBase(BaseModel):
    actual_id: str
    name: str
    is_income: bool = False
    sort_order: int = 0
    hidden: bool = False


class CategoryGroupCreate(CategoryGroupBase):
    pass


class CategoryGroupResponse(CategoryGroupBase):
    id: int
    created_at: datetime
    categories: List["CategoryResponse"] = []
    
    class Config:
        from_attributes = True


class CategoryBase(BaseModel):
    actual_id: str
    group_id: int
    name: str
    is_income: bool = False
    hidden: bool = False
    sort_order: int = 0


class CategoryCreate(CategoryBase):
    pass


class CategoryUpdate(BaseModel):
    name: Optional[str] = None
    group_id: Optional[int] = None
    is_income: Optional[bool] = None
    hidden: Optional[bool] = None
    sort_order: Optional[int] = None


class CategoryResponse(CategoryBase):
    id: int
    created_at: datetime
    group_name: Optional[str] = None
    group_is_income: Optional[bool] = None
    
    class Config:
        from_attributes = True


# Budget Schemas
class BudgetBase(BaseModel):
    actual_id: str
    name: str
    month: str  # YYYY-MM


class BudgetCreate(BudgetBase):
    pass


class BudgetResponse(BudgetBase):
    id: int
    created_at: datetime
    updated_at: datetime
    items: List["BudgetItemResponse"] = []
    
    class Config:
        from_attributes = True


class BudgetItemBase(BaseModel):
    category_id: int
    budgeted: int = 0


class BudgetItemCreate(BudgetItemBase):
    pass


class BudgetItemUpdate(BaseModel):
    budgeted: int


class BudgetItemResponse(BudgetItemBase):
    id: int
    budget_id: int
    spent: int
    category_name: Optional[str] = None
    category_group_name: Optional[str] = None
    category_is_income: Optional[bool] = None
    
    class Config:
        from_attributes = True


class EnvelopeResponse(BaseModel):
    category_id: int
    category_name: str
    category_group_name: str
    category_group_is_income: bool
    budgeted: int
    spent: int
    remaining: int
    percent_used: float
    sort_order: int


class BudgetEnvelopeResponse(BaseModel):
    month: str
    income_envelopes: List[EnvelopeResponse]
    expense_envelopes: List[EnvelopeResponse]
    total_budgeted_income: int
    total_spent_income: int
    total_budgeted_expense: int
    total_spent_expense: int


# Report Schemas
class SpendingByCategoryResponse(BaseModel):
    category_id: int
    category_name: str
    category_group_name: str
    amount: int
    percentage: float


class SpendingTrendsResponse(BaseModel):
    months: List[str]
    category_groups: List[dict]  # {name, is_income, data: [int]}


class IncomeVsExpenseResponse(BaseModel):
    months: List[str]
    income: List[int]
    expense: List[int]
    net: List[int]


class NetWorthResponse(BaseModel):
    months: List[str]
    assets: List[int]
    liabilities: List[int]
    net_worth: List[int]


class BudgetVarianceResponse(BaseModel):
    category_id: int
    category_name: str
    category_group_name: str
    budgeted: int
    spent: int
    variance: int
    percent_used: float


class CategoryDetailResponse(BaseModel):
    category_id: int
    category_name: str
    category_group_name: str
    monthly_spending: List[dict]  # {month, amount, budgeted}
    transactions: List[TransactionResponse]


# Sync Schemas
class SyncStatusResponse(BaseModel):
    last_full_sync: Optional[datetime]
    last_incremental_sync: Optional[datetime]
    pending_mutations: int
    is_syncing: bool
    last_error: Optional[str]


class SyncLogResponse(BaseModel):
    id: int
    entity_type: str
    entity_id: str
    action: str
    status: str
    error: Optional[str]
    created_at: datetime
    synced_at: Optional[datetime]
    
    class Config:
        from_attributes = True


# Update forward references
CategoryGroupResponse.model_rebuild()
CategoryResponse.model_rebuild()
BudgetResponse.model_rebuild()
BudgetItemResponse.model_rebuild()
