from fastapi import APIRouter, Depends, HTTPException, Query
from typing import Optional, List
from app.api.deps import get_current_user
from app.services.budget_service import BudgetService
from app.models import User

router = APIRouter(prefix="/api/budgets", tags=["budgets"])


@router.get("")
def list_budgets(current_user: User = Depends(get_current_user)):
    """List available budget months."""
    service = BudgetService(current_user.id)
    return service.get_budgets()


@router.get("/{month}")
def get_budget(month: str, current_user: User = Depends(get_current_user)):
    """Get full budget for a month."""
    service = BudgetService(current_user.id)
    budget = service.get_budget(month)
    if not budget:
        raise HTTPException(status_code=404, detail="Budget not found")
    return budget


@router.get("/{month}/envelopes")
def get_envelope_view(month: str, current_user: User = Depends(get_current_user)):
    """Get envelope view: budgeted vs spent per category."""
    service = BudgetService(current_user.id)
    return service.get_envelope_view(month)


@router.post("/{month}/items")
def set_budget_item(
    month: str,
    category_id: int,
    budgeted: int,
    current_user: User = Depends(get_current_user),
):
    """Set budgeted amount for a category in a month."""
    service = BudgetService(current_user.id)
    item = service.update_budget_item(month, category_id, budgeted)
    if not item:
        raise HTTPException(status_code=404, detail="Budget not found")
    return item


@router.patch("/{month}/items/{category_id}")
def update_budget_item(
    month: str,
    category_id: int,
    budgeted: int,
    current_user: User = Depends(get_current_user),
):
    """Update budgeted amount for a category."""
    service = BudgetService(current_user.id)
    item = service.update_budget_item(month, category_id, budgeted)
    if not item:
        raise HTTPException(status_code=404, detail="Budget not found")
    return item


@router.post("/{month}/refresh-spent")
def refresh_spent_amounts(month: str, current_user: User = Depends(get_current_user)):
    """Recalculate spent amounts from transactions."""
    service = BudgetService(current_user.id)
    updated = service.refresh_spent_amounts(month)
    return {"updated": updated}
