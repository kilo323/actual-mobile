from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.templating import Jinja2Templates
from app.api.deps import get_current_user
from app.services.sync_service import SyncService
from app.models import User
from app.database import engine
from sqlmodel import Session, select
from app.models import SyncLog, ActualCredentials
from datetime import datetime
import os

router = APIRouter(prefix="/api/sync", tags=["sync"])

templates_dir = os.path.join(os.path.dirname(__file__), "..", "..", "templates")
templates = Jinja2Templates(directory=templates_dir)


@router.post("")
async def trigger_sync(request: Request, current_user: User = Depends(get_current_user)):
    """Trigger a manual sync for the current user."""
    service = SyncService(current_user.id)
    result = await service.full_sync()

    if result.errors:
        return templates.TemplateResponse("partials/sync_result.html", {
            "request": request,
            "status": "error",
            "message": "; ".join(result.errors),
        })

    return templates.TemplateResponse("partials/sync_result.html", {
        "request": request,
        "status": "success",
        "message": f"Synced {result.accounts_synced} accounts, {result.transactions_synced} transactions, {result.budgets_synced} budgets",
    })


@router.get("/status")
def get_sync_status(current_user: User = Depends(get_current_user)):
    """Get sync status for the current user."""
    with Session(engine) as session:
        creds = session.exec(
            select(ActualCredentials).where(ActualCredentials.user_id == current_user.id)
        ).first()
        
        if not creds:
            return {
                "configured": False,
                "sync_enabled": False,
                "last_sync_at": None,
            }
        
        return {
            "configured": True,
            "sync_enabled": creds.sync_enabled,
            "last_sync_at": creds.last_sync_at.isoformat() if creds.last_sync_at else None,
        }


@router.get("/logs")
async def get_sync_logs(
    request: Request,
    limit: int = 20,
    current_user: User = Depends(get_current_user),
):
    """Return sync history as an HTML partial."""
    with Session(engine) as session:
        logs = session.exec(
            select(SyncLog)
            .where(SyncLog.user_id == current_user.id)
            .order_by(SyncLog.started_at.desc())
            .limit(limit)
        ).all()
    
    return templates.TemplateResponse("partials/sync_logs.html", {
        "request": request,
        "logs": logs,
    })
