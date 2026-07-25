from fastapi import APIRouter, Depends, HTTPException, Query
from sqlmodel import Session
from datetime import date
from typing import Optional, List
from app.api.deps import get_current_user, get_session
from app.services.transaction_service import TransactionService
from app.schemas import (
    TransactionResponse,
    TransactionListResponse,
    TransactionUpdate,
    BulkCategorizeRequest,
)
from app.models import User

router = APIRouter(prefix="/api/transactions", tags=["transactions"])


@router.get("", response_model=TransactionListResponse)
def list_transactions(
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    account_id: Optional[int] = None,
    category_id: Optional[int] = None,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    search: Optional[str] = None,
    uncategorized_only: bool = False,
    current_user: User = Depends(get_current_user),
):
    """List transactions with filters and pagination."""
    service = TransactionService(current_user.id)
    return service.get_transactions(
        page=page,
        page_size=page_size,
        account_id=account_id,
        category_id=category_id,
        start_date=start_date,
        end_date=end_date,
        search=search,
        uncategorized_only=uncategorized_only,
    )


@router.get("/uncategorized", response_model=TransactionListResponse)
def get_uncategorized_transactions(
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    current_user: User = Depends(get_current_user),
):
    """Get uncategorized transactions."""
    service = TransactionService(current_user.id)
    return service.get_transactions(
        page=page,
        page_size=page_size,
        uncategorized_only=True,
    )


@router.get("/summary")
def get_monthly_summary(
    year: int,
    month: int,
    current_user: User = Depends(get_current_user),
):
    """Get transaction summary for a month (for budget calculations)."""
    service = TransactionService(current_user.id)
    return service.get_monthly_summary(year, month)


@router.get("/{transaction_id}", response_model=TransactionResponse)
def get_transaction(
    transaction_id: int,
    current_user: User = Depends(get_current_user),
):
    """Get a single transaction."""
    service = TransactionService(current_user.id)
    txn = service.get_transaction(transaction_id)
    if not txn:
        raise HTTPException(status_code=404, detail="Transaction not found")
    return txn


@router.patch("/{transaction_id}", response_model=TransactionResponse)
def update_transaction(
    transaction_id: int,
    update_data: TransactionUpdate,
    current_user: User = Depends(get_current_user),
):
    """Update a transaction (categorize, edit payee, notes, etc.)."""
    service = TransactionService(current_user.id)
    txn = service.update_transaction(
        transaction_id=transaction_id,
        category_id=update_data.category_id,
        payee_name=update_data.payee_name,
        notes=update_data.notes,
        amount=update_data.amount,
        date=update_data.date,
        cleared=update_data.cleared,
        pending=update_data.pending,
    )
    if not txn:
        raise HTTPException(status_code=404, detail="Transaction not found")
    return txn


@router.post("/bulk-categorize")
def bulk_categorize(
    request: BulkCategorizeRequest,
    current_user: User = Depends(get_current_user),
):
    """Bulk categorize multiple transactions."""
    service = TransactionService(current_user.id)
    updated = service.bulk_categorize(request.transaction_ids, request.category_id)
    return {"updated": updated}
