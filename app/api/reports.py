from fastapi import APIRouter, Depends, HTTPException
from typing import List
from app.api.deps import get_current_user
from app.services.transaction_service import TransactionService
from app.services.report_service import ReportService
from app.models import User
from datetime import date

router = APIRouter(prefix="/api/reports", tags=["reports"])


@router.get("/spending-by-category")
def spending_by_category(
    start_date: date,
    end_date: date,
    group_id: int = None,
    current_user: User = Depends(get_current_user),
):
    """Get spending breakdown by category."""
    service = ReportService(current_user.id)
    return service.spending_by_category(start_date, end_date, group_id)


@router.get("/spending-trends")
def spending_trends(
    months: int = 12,
    current_user: User = Depends(get_current_user),
):
    """Get month-over-month spending trends by category group."""
    service = ReportService(current_user.id)
    return service.spending_trends(months)


@router.get("/income-vs-expense")
def income_vs_expense(
    months: int = 12,
    current_user: User = Depends(get_current_user),
):
    """Get monthly income vs expense."""
    service = ReportService(current_user.id)
    return service.income_vs_expense(months)


@router.get("/net-worth")
def net_worth(
    months: int = 24,
    current_user: User = Depends(get_current_user),
):
    """Get net worth over time."""
    service = ReportService(current_user.id)
    return service.net_worth(months)


@router.get("/budget-variance")
def budget_variance(
    month: str,
    current_user: User = Depends(get_current_user),
):
    """Get budget vs actual for a month."""
    service = ReportService(current_user.id)
    return service.budget_variance(month)


@router.get("/category-detail/{category_id}")
def category_detail(
    category_id: int,
    months: int = 12,
    current_user: User = Depends(get_current_user),
):
    """Get detailed view for a category."""
    service = ReportService(current_user.id)
    return service.category_detail(category_id, months)
