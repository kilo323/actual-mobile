from celery import shared_task
from app.services.sync_service import SyncService, SyncResult
from app.config import get_settings
from datetime import datetime, timedelta
import logging

settings = get_settings()
logger = logging.getLogger(__name__)


@shared_task(bind=True, max_retries=3)
def scheduled_full_sync(self):
    """Run full sync for all users with Actual credentials."""
    from app.database import session_scope
    from app.models import ActualCredentials
    from sqlmodel import select
    
    with session_scope() as session:
        creds = session.exec(select(ActualCredentials).where(ActualCredentials.sync_enabled == True)).all()
        user_ids = [c.user_id for c in creds]
    
    for user_id in user_ids:
        try:
            sync_service = SyncService(user_id)
            import asyncio
            result = asyncio.run(sync_service.full_sync())
            logger.info(f"Full sync completed for user {user_id}: {result.accounts_synced} accounts, {result.transactions_synced} transactions")
        except Exception as e:
            logger.error(f"Full sync failed for user {user_id}: {e}")
            raise self.retry(exc=e, countdown=60)


@shared_task(bind=True, max_retries=3)
def push_offline_mutations(self):
    """Push offline mutations for all users."""
    from app.database import session_scope
    from app.models import OfflineMutation
    from sqlmodel import select
    
    with session_scope() as session:
        # Get users with pending mutations
        user_ids = session.exec(
            select(OfflineMutation.user_id)
            .where(OfflineMutation.synced_at.is_(None))
            .distinct()
        ).all()
    
    for user_id in user_ids:
        try:
            sync_service = SyncService(user_id)
            import asyncio
            result = SyncResult()
            asyncio.run(sync_service._push_offline_mutations(result))
            logger.info(f"Pushed offline mutations for user {user_id}")
        except Exception as e:
            logger.error(f"Failed to push offline mutations for user {user_id}: {e}")
            raise self.retry(exc=e, countdown=30)


@shared_task(bind=True, max_retries=3)
def incremental_sync(self):
    """Run incremental sync for all users."""
    from app.database import session_scope
    from app.models import ActualCredentials
    from sqlmodel import select
    
    with session_scope() as session:
        creds = session.exec(select(ActualCredentials).where(ActualCredentials.sync_enabled == True)).all()
        sync_targets = [(c.user_id, c.last_sync_at) for c in creds]
    
    for user_id, last_sync_at in sync_targets:
        try:
            sync_service = SyncService(user_id)
            since = last_sync_at or datetime.utcnow() - timedelta(hours=1)
            import asyncio
            result = asyncio.run(sync_service.incremental_sync(since))
            logger.info(f"Incremental sync completed for user {user_id}")
        except Exception as e:
            logger.error(f"Incremental sync failed for user {user_id}: {e}")
            raise self.retry(exc=e, countdown=60)
