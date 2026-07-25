"""Frontend template routes for HTMX partials."""
from fastapi import APIRouter, Depends, Request, Response
from fastapi.templating import Jinja2Templates
from app.api.deps import get_current_user
from app.models import User
from app.services.report_service import ReportService
from app.database import engine
from sqlmodel import Session, select
from app.models import Account, CategoryGroup, Category, Budget, Transaction
from datetime import date, datetime
import os

router = APIRouter(prefix="/partials", tags=["partials"])

templates_dir = os.path.join(os.path.dirname(__file__), "..", "..", "templates")
templates = Jinja2Templates(directory=templates_dir)
templates.env.globals["now"] = datetime.now


def _format_date(value, fmt='%b %d, %Y'):
    """Jinja2 filter: format an ISO date string or date object."""
    if not value:
        return ''
    if isinstance(value, str):
        from datetime import date as date_cls
        value = date_cls.fromisoformat(value)
    return value.strftime(fmt)


templates.env.filters["format_date"] = _format_date


@router.get("/dashboard")
async def dashboard_partial(request: Request, current_user: User = Depends(get_current_user)):
    """HTMX partial: dashboard content."""
    with Session(engine) as session:
        accounts = session.exec(select(Account).where(Account.closed == False)).all()
        total_balance = sum(a.balance for a in accounts)
        
        # Recent uncategorized count
        uncategorized = session.exec(
            select(Transaction).where(Transaction.category_id.is_(None))
        ).all()
        
        return templates.TemplateResponse("partials/dashboard.html", {
            "request": request,
            "user": current_user,
            "accounts": accounts,
            "total_balance": total_balance,
            "uncategorized_count": len(uncategorized),
        })


@router.get("/accounts")
async def accounts_partial(request: Request, current_user: User = Depends(get_current_user)):
    """HTMX partial: accounts list."""
    with Session(engine) as session:
        accounts = session.exec(
            select(Account).order_by(Account.sort_order, Account.name)
        ).all()
        return templates.TemplateResponse("partials/accounts.html", {
            "request": request,
            "accounts": accounts,
        })


@router.get("/budgets/{month}")
async def budget_partial(request: Request, month: str, current_user: User = Depends(get_current_user)):
    """HTMX partial: budget envelopes for a month."""
    from app.services.budget_service import BudgetService
    service = BudgetService(current_user.id)
    data = service.get_envelope_view(month)
    return templates.TemplateResponse("partials/budgets.html", {
        "request": request,
        "month": month,
        **data,
    })


@router.get("/transactions")
async def transactions_partial(
    request: Request,
    page: int = 1,
    account_id: int = None,
    category_id: int = None,
    search: str = None,
    current_user: User = Depends(get_current_user),
):
    """HTMX partial: transactions list."""
    from app.services.transaction_service import TransactionService
    service = TransactionService(current_user.id)
    result = service.get_transactions(
        page=page,
        page_size=30,
        account_id=account_id,
        category_id=category_id,
        search=search,
    )
    return templates.TemplateResponse("partials/transactions.html", {
        "request": request,
        "transactions": result["transactions"],
        "total": result["total"],
        "page": page,
        "page_size": result["page_size"],
    })


@router.get("/reports/{report_type}")
async def report_partial(
    request: Request,
    report_type: str,
    months: int = 12,
    current_user: User = Depends(get_current_user),
):
    """HTMX partial: report content."""
    service = ReportService(current_user.id)
    data = {}
    
    if report_type == "spending-trends":
        data = service.spending_trends(months)
    elif report_type == "income-vs-expense":
        data = service.income_vs_expense(months)
    elif report_type == "net-worth":
        data = service.net_worth(months)
    
    return templates.TemplateResponse(f"partials/reports/{report_type}.html", {
        "request": request,
        "data": data,
    })


@router.get("/settings")
async def settings_partial(request: Request, current_user: User = Depends(get_current_user)):
    """HTMX partial: settings page."""
    from app.services.actual_client import get_actual_client
    from app.services.auth_service import get_actual_credentials
    
    creds = get_actual_credentials(current_user.id)
    return templates.TemplateResponse("partials/settings.html", {
        "request": request,
        "user": current_user,
        "credentials": creds,
    })
