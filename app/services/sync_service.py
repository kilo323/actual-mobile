"""
Sync service for downloading Actual Budget data and merging into the local database.

Actual Budget is local-first: the server stores a SQLite budget file.
This service:
  1. Downloads the budget SQLite file via the ActualClient
  2. Reads accounts, categories, transactions, budgets from it
  3. Upserts them into the app's local SQLModel database
  4. Pushes offline mutations back to Actual via CRDT sync (safe for multi-user)
"""

from datetime import datetime
from typing import Optional, List, Dict, Any
from sqlmodel import Session, select
from app.models import (
    User, Account, CategoryGroup, Category, Budget, BudgetItem, Transaction,
    SyncLog, OfflineMutation
)
from app.services.offline_service import OfflineService
from app.services.actual_client import ActualClient, ActualAPIError
from app.database import engine
from app.config import get_settings
import logging

settings = get_settings()
logger = logging.getLogger(__name__)


class SyncResult:
    def __init__(self):
        self.accounts_synced: int = 0
        self.category_groups_synced: int = 0
        self.categories_synced: int = 0
        self.transactions_synced: int = 0
        self.budgets_synced: int = 0
        self.errors: List[str] = []
        self.started_at = datetime.utcnow()
        self.completed_at: Optional[datetime] = None

    def mark_completed(self):
        self.completed_at = datetime.utcnow()

    @property
    def duration_seconds(self) -> float:
        end = self.completed_at or datetime.utcnow()
        return (end - self.started_at).total_seconds()


class SyncService:
    def __init__(self, user_id: int):
        self.user_id = user_id
        self.actual_client = ActualClient(user_id)

    async def full_sync(self) -> SyncResult:
        """
        Perform a full sync: download budget SQLite → read data → upsert into local DB.
        """
        result = SyncResult()

        # Create sync log entry
        sync_log = None
        with Session(engine) as session:
            sync_log = SyncLog(
                user_id=self.user_id,
                action="full_sync",
                status="running",
                started_at=result.started_at,
            )
            session.add(sync_log)
            session.commit()
            session.refresh(sync_log)
            log_id = sync_log.id

        try:
            # 1. Login to Actual server
            await self.actual_client.login()

            # 2. Download the budget SQLite file
            await self.actual_client.download_budget(force=True)

            # 3. Read data from the downloaded SQLite and merge into local DB
            accounts = self.actual_client.get_accounts()
            await self._merge_accounts(accounts, result)

            category_groups = self.actual_client.get_category_groups()
            await self._merge_category_groups(category_groups, result)

            categories = self.actual_client.get_categories()
            await self._merge_categories(categories, result)

            transactions = self.actual_client.get_transactions()
            await self._merge_transactions(transactions, result)

            budgets = self.actual_client.get_budgets()
            budget_items = self.actual_client.get_budget_items()
            await self._merge_budgets(budgets, budget_items, result)

            # 4. Push any queued offline mutations to Actual
            await self._push_offline_mutations(result)

            # 5. Update last sync time
            await self._update_last_sync_time()

        except ActualAPIError as e:
            result.errors.append(f"Actual API error: {e.message}")
            logger.error(f"Sync failed for user {self.user_id}: {e.message}")
        except Exception as e:
            result.errors.append(f"Unexpected error: {str(e)}")
            logger.exception(f"Sync failed for user {self.user_id}")
        finally:
            result.mark_completed()
            await self.actual_client.close()

            # Update sync log with results
            with Session(engine) as session:
                log = session.get(SyncLog, log_id)
                if log:
                    log.status = "success" if not result.errors else "failed"
                    log.accounts_synced = result.accounts_synced
                    log.category_groups_synced = result.category_groups_synced
                    log.categories_synced = result.categories_synced
                    log.transactions_synced = result.transactions_synced
                    log.budgets_synced = result.budgets_synced
                    log.error = "; ".join(result.errors) if result.errors else None
                    log.completed_at = result.completed_at
                    session.commit()

        return result

    async def incremental_sync(self, since: datetime) -> SyncResult:
        """
        Perform an incremental sync.

        Since Actual uses a local-first SQLite model, there's no true incremental
        API — we re-download the full budget file. The SQLite file is typically
        small (a few MB), so this is fast.
        """
        # For now, incremental sync is the same as full sync
        # In the future, we could diff the SQLite files or use CRDT sync
        return await self.full_sync()

    async def _push_offline_mutations(self, result: SyncResult):
        """
        Push queued offline mutations to the Actual server.

        Strategy:
        1. Download current budget SQLite
        2. Apply mutation changes directly to the SQLite file
        3. Send CRDT messages for each change (safe for multi-user)
        4. Upload the modified SQLite back to the server

        The CRDT messages ensure that changes from multiple clients merge
        correctly via last-writer-wins using HLC timestamps. The SQLite
        upload provides immediate consistency for the mobile app.
        """
        with Session(engine) as session:
            mutations = session.exec(
                select(OfflineMutation)
                .where(OfflineMutation.user_id == self.user_id)
                .where(OfflineMutation.synced_at.is_(None))
                .order_by(OfflineMutation.created_at)
            ).all()

            if not mutations:
                return

            logger.info(
                f"Pushing {len(mutations)} offline mutations for user {self.user_id}"
            )

            try:
                # 1. Get the category actual_id map from local DB
                category_map = {
                    c.id: c.actual_id
                    for c in session.exec(select(Category)).all()
                }

                # 2. Build transaction changes from mutations
                transaction_changes = []
                for mutation in mutations:
                    if mutation.entity_type != "transaction":
                        continue
                    if mutation.action != "update":
                        continue

                    payload = mutation.payload
                    txn_id = payload.get("id")
                    if not txn_id:
                        continue

                    change = {"transaction_id": txn_id}

                    # Map local category_id to Actual category UUID
                    if "category_id" in payload:
                        local_cat_id = payload["category_id"]
                        if local_cat_id is not None:
                            actual_cat_id = category_map.get(local_cat_id)
                            if actual_cat_id:
                                change["category_id"] = actual_cat_id
                            else:
                                logger.warning(
                                    f"Category {local_cat_id} not found in map"
                                )
                                continue
                        else:
                            change["category_id"] = None

                    # Payee name change
                    if "payee_name" in payload:
                        change["payee_name"] = payload["payee_name"]

                    # Notes change
                    if "notes" in payload:
                        change["notes"] = payload["notes"]

                    transaction_changes.append(change)

                if not transaction_changes:
                    logger.info("No transaction changes to push")
                    # Mark non-transaction mutations as synced
                    non_txn_ids = [
                        m.id for m in mutations if m.entity_type != "transaction"
                    ]
                    if non_txn_ids:
                        offline_svc = OfflineService(self.user_id)
                        offline_svc.mark_synced(non_txn_ids)
                    return

                # 3. Download current budget (force fresh)
                await self.actual_client.download_budget(force=True)

                # 4. Apply changes to the SQLite file
                self.actual_client.modify_budget(transaction_changes)

                # 5. Send CRDT messages (safe for multi-user conflict resolution)
                received = await self.actual_client.sync_crdt_changes(
                    transaction_changes
                )
                if received:
                    logger.info(
                        f"Received {len(received)} CRDT messages from other clients "
                        f"during mutation push"
                    )

                # 6. Upload modified budget back to server
                await self.actual_client.upload_budget()

                # 7. Mark all mutations as synced
                offline_svc = OfflineService(self.user_id)
                offline_svc.mark_synced([m.id for m in mutations])

                logger.info(
                    f"Successfully pushed {len(transaction_changes)} "
                    f"transaction changes to Actual"
                )

            except Exception as e:
                logger.exception(
                    f"Failed to push offline mutations for user {self.user_id}"
                )
                result.errors.append(f"Failed to sync changes to Actual: {str(e)}")

    async def _merge_accounts(self, accounts: List[Dict], result: SyncResult):
        """Upsert accounts from the downloaded budget into local DB."""
        with Session(engine) as session:
            existing = {
                a.actual_id: a
                for a in session.exec(select(Account)).all()
            }

            for acc_data in accounts:
                actual_id = acc_data["id"]
                account = existing.get(actual_id)

                if account:
                    account.name = acc_data["name"]
                    account.type = acc_data["type"]
                    account.closed = acc_data.get("closed", False)
                    account.off_budget = acc_data.get("off_budget", False)
                    account.sort_order = acc_data.get("sort_order") or 0
                    account.updated_at = datetime.utcnow()
                else:
                    account = Account(
                        actual_id=actual_id,
                        name=acc_data["name"],
                        type=acc_data["type"],
                        currency="USD",
                        closed=acc_data.get("closed", False),
                        off_budget=acc_data.get("off_budget", False),
                        sort_order=acc_data.get("sort_order") or 0,
                    )
                    session.add(account)

                result.accounts_synced += 1

            session.commit()
    
    async def _merge_category_groups(self, groups: List[Dict], result: SyncResult):
        """Upsert category groups from the downloaded budget into local DB."""
        with Session(engine) as session:
            existing = {
                cg.actual_id: cg
                for cg in session.exec(select(CategoryGroup)).all()
            }

            for group_data in groups:
                actual_id = group_data["id"]
                group = existing.get(actual_id)

                if group:
                    group.name = group_data["name"]
                    group.is_income = group_data.get("is_income", False)
                    group.sort_order = group_data.get("sort_order") or 0
                    group.hidden = group_data.get("hidden", False)
                else:
                    group = CategoryGroup(
                        actual_id=actual_id,
                        name=group_data["name"],
                        is_income=group_data.get("is_income", False),
                        sort_order=group_data.get("sort_order") or 0,
                        hidden=group_data.get("hidden", False),
                    )
                    session.add(group)

                result.category_groups_synced += 1

            session.commit()

    async def _merge_categories(self, categories: List[Dict], result: SyncResult):
        """Upsert categories from the downloaded budget into local DB."""
        with Session(engine) as session:
            # Build lookup: actual_id → local DB id for category groups
            group_id_map = {
                cg.actual_id: cg.id
                for cg in session.exec(select(CategoryGroup)).all()
            }

            existing = {
                c.actual_id: c
                for c in session.exec(select(Category)).all()
            }

            for cat_data in categories:
                actual_id = cat_data["id"]
                group_actual_id = cat_data["group_id"]
                local_group_id = group_id_map.get(group_actual_id)

                if not local_group_id:
                    result.errors.append(
                        f"Category group {group_actual_id} not found for category {cat_data['name']}"
                    )
                    continue

                category = existing.get(actual_id)

                if category:
                    category.name = cat_data["name"]
                    category.group_id = local_group_id
                    category.is_income = cat_data.get("is_income", False)
                    category.hidden = cat_data.get("hidden", False)
                    category.sort_order = cat_data.get("sort_order") or 0
                else:
                    category = Category(
                        actual_id=actual_id,
                        group_id=local_group_id,
                        name=cat_data["name"],
                        is_income=cat_data.get("is_income", False),
                        hidden=cat_data.get("hidden", False),
                        sort_order=cat_data.get("sort_order") or 0,
                    )
                    session.add(category)

                result.categories_synced += 1

            session.commit()

    async def _merge_transactions(self, transactions: List[Dict], result: SyncResult):
        """Upsert transactions from the downloaded budget into local DB."""
        with Session(engine) as session:
            # Build lookup maps: actual_id → local DB id
            account_id_map = {
                a.actual_id: a.id
                for a in session.exec(select(Account)).all()
            }
            category_id_map = {
                c.actual_id: c.id
                for c in session.exec(select(Category)).all()
            }
            existing = {
                t.actual_id: t
                for t in session.exec(select(Transaction)).all()
            }

            for txn_data in transactions:
                actual_id = txn_data["id"]
                local_account_id = account_id_map.get(txn_data["account_id"])
                if not local_account_id:
                    result.errors.append(
                        f"Account {txn_data['account_id']} not found for transaction {actual_id}"
                    )
                    continue

                local_category_id = None
                if txn_data.get("category_id"):
                    local_category_id = category_id_map.get(txn_data["category_id"])

                # Parse date — Actual stores as YYYYMMDD integer (e.g. 20260722)
                txn_date = txn_data["date"]
                if isinstance(txn_date, int):
                    txn_date = datetime.strptime(str(txn_date), "%Y%m%d").date()
                elif isinstance(txn_date, str):
                    # Handle both YYYY-MM-DD and YYYYMMDD formats
                    if "-" in txn_date:
                        txn_date = datetime.strptime(txn_date, "%Y-%m-%d").date()
                    else:
                        txn_date = datetime.strptime(txn_date, "%Y%m%d").date()

                transaction = existing.get(actual_id)

                if transaction:
                    transaction.account_id = local_account_id
                    transaction.category_id = local_category_id
                    transaction.payee_name = txn_data.get("payee_name")
                    transaction.notes = txn_data.get("notes")
                    transaction.amount = txn_data["amount"]
                    transaction.date = txn_date
                    transaction.cleared = txn_data.get("cleared", "uncleared")
                    transaction.pending = txn_data.get("pending", False)
                    transaction.transfer_id = txn_data.get("transfer_id")
                    transaction.updated_at = datetime.utcnow()
                else:
                    transaction = Transaction(
                        actual_id=actual_id,
                        account_id=local_account_id,
                        category_id=local_category_id,
                        payee_name=txn_data.get("payee_name"),
                        notes=txn_data.get("notes"),
                        amount=txn_data["amount"],
                        date=txn_date,
                        cleared=txn_data.get("cleared", "uncleared"),
                        pending=txn_data.get("pending", False),
                        transfer_id=txn_data.get("transfer_id"),
                    )
                    session.add(transaction)

                result.transactions_synced += 1

            session.commit()

    async def _merge_budgets(
        self,
        budgets: List[Dict],
        budget_items: List[Dict],
        result: SyncResult,
    ):
        """
        Upsert budgets and budget items from the downloaded budget into local DB.

        Args:
            budgets: List of {"month": YYYYMM_int} from zero_budgets DISTINCT months
            budget_items: List of {"id", "month", "category_id", "amount", "carryover"}
                          from zero_budgets flat table
        """
        with Session(engine) as session:
            # Build category lookup: actual_id → local DB id
            category_id_map = {
                c.actual_id: c.id
                for c in session.exec(select(Category)).all()
            }

            # Group budget items by month
            items_by_month: Dict[int, List[Dict]] = {}
            for item in budget_items:
                month = item["month"]
                items_by_month.setdefault(month, []).append(item)

            existing_budgets = {
                b.actual_id: b
                for b in session.exec(select(Budget)).all()
            }

            for budget_data in budgets:
                month_int = budget_data["month"]  # e.g. 202607
                # Use string month as actual_id for dedup
                actual_id = str(month_int)
                # Convert YYYYMM int to YYYY-MM string for the model
                month_str = f"{str(month_int)[:4]}-{str(month_int)[4:6]}"

                budget = existing_budgets.get(actual_id)
                if budget:
                    budget.name = month_str
                    budget.month = month_str
                    budget.updated_at = datetime.utcnow()
                else:
                    budget = Budget(
                        actual_id=actual_id,
                        name=month_str,
                        month=month_str,
                    )
                    session.add(budget)

                session.flush()  # Get budget.id

                # Upsert budget items for this month
                month_items = items_by_month.get(month_int, [])
                existing_items = {
                    (bi.budget_id, bi.category_id): bi
                    for bi in session.exec(
                        select(BudgetItem).where(BudgetItem.budget_id == budget.id)
                    ).all()
                }

                for item_data in month_items:
                    local_cat_id = category_id_map.get(item_data["category_id"])
                    if not local_cat_id:
                        continue

                    key = (budget.id, local_cat_id)
                    item = existing_items.get(key)

                    if item:
                        item.budgeted = item_data.get("amount") or 0
                    else:
                        item = BudgetItem(
                            budget_id=budget.id,
                            category_id=local_cat_id,
                            budgeted=item_data.get("amount") or 0,
                            spent=0,  # Calculated separately
                        )
                        session.add(item)

                result.budgets_synced += 1

            session.commit()

    async def _update_last_sync_time(self):
        """Update the last_sync_at timestamp on the user's credentials."""
        from app.models import ActualCredentials

        with Session(engine) as session:
            creds = session.exec(
                select(ActualCredentials).where(ActualCredentials.user_id == self.user_id)
            ).first()
            if creds:
                creds.last_sync_at = datetime.utcnow()
                session.add(creds)
                session.commit()


async def queue_offline_mutation(
    user_id: int,
    entity_type: str,
    entity_id: Optional[str],
    action: str,
    payload: Dict[str, Any]
):
    """Queue a mutation for offline sync."""
    with Session(engine) as session:
        mutation = OfflineMutation(
            user_id=user_id,
            entity_type=entity_type,
            entity_id=entity_id,
            action=action,
            payload=payload,
        )
        session.add(mutation)
        session.commit()
