from fastapi import APIRouter, Depends, HTTPException
from typing import List
from app.api.deps import get_current_user
from app.models import User, Account
from app.database import engine
from sqlmodel import Session, select

router = APIRouter(prefix="/api/accounts", tags=["accounts"])


@router.get("")
def list_accounts(current_user: User = Depends(get_current_user)):
    """List all accounts."""
    with Session(engine) as session:
        accounts = session.exec(
            select(Account).order_by(Account.sort_order, Account.name)
        ).all()
        return [
            {
                "id": a.id,
                "actual_id": a.actual_id,
                "name": a.name,
                "type": a.type,
                "currency": a.currency,
                "balance": a.balance,
                "closed": a.closed,
                "off_budget": a.off_budget,
                "sort_order": a.sort_order,
                "created_at": a.created_at.isoformat() if a.created_at else None,
                "updated_at": a.updated_at.isoformat() if a.updated_at else None,
            }
            for a in accounts
        ]


@router.get("/{account_id}")
def get_account(account_id: int, current_user: User = Depends(get_current_user)):
    """Get account by ID."""
    with Session(engine) as session:
        account = session.get(Account, account_id)
        if not account:
            raise HTTPException(status_code=404, detail="Account not found")
        return {
            "id": account.id,
            "actual_id": account.actual_id,
            "name": account.name,
            "type": account.type,
            "currency": account.currency,
            "balance": account.balance,
            "closed": account.closed,
            "off_budget": account.off_budget,
            "sort_order": account.sort_order,
            "created_at": account.created_at.isoformat() if account.created_at else None,
            "updated_at": account.updated_at.isoformat() if account.updated_at else None,
        }
