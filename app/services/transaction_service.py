from datetime import datetime, date
from typing import Optional, List, Dict, Any
from sqlmodel import Session, select, func, and_
from app.models import Transaction, Account, Category, CategoryGroup, Budget, BudgetItem
from app.database import engine
from app.services.sync_service import queue_offline_mutation
from app.config import get_settings
import math
import asyncio

settings = get_settings()


class TransactionService:
    def __init__(self, user_id: int):
        self.user_id = user_id
    
    def get_transactions(
        self,
        page: int = 1,
        page_size: int = 50,
        account_id: Optional[int] = None,
        category_id: Optional[int] = None,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        search: Optional[str] = None,
        uncategorized_only: bool = False,
    ) -> Dict[str, Any]:
        with Session(engine) as session:
            query = select(Transaction).join(Account).join(Category, isouter=True).join(CategoryGroup, isouter=True)
            
            # Filters
            if account_id:
                query = query.where(Transaction.account_id == account_id)
            if category_id:
                query = query.where(Transaction.category_id == category_id)
            if start_date:
                query = query.where(Transaction.date >= start_date)
            if end_date:
                query = query.where(Transaction.date <= end_date)
            if uncategorized_only:
                query = query.where(Transaction.category_id.is_(None))
            if search:
                query = query.where(
                    Transaction.payee_name.ilike(f"%{search}%") |
                    Transaction.notes.ilike(f"%{search}%")
                )
            
            # Order by date desc
            query = query.order_by(Transaction.date.desc(), Transaction.created_at.desc())
            
            # Count total
            count_query = select(func.count()).select_from(query.subquery())
            total = session.exec(count_query).one()
            
            # Paginate
            offset = (page - 1) * page_size
            query = query.offset(offset).limit(page_size)
            
            transactions = session.exec(query).all()
            
            # Build response with related data
            results = []
            for txn in transactions:
                results.append({
                    "id": txn.id,
                    "actual_id": txn.actual_id,
                    "account_id": txn.account_id,
                    "account_name": txn.account.name if txn.account else None,
                    "category_id": txn.category_id,
                    "category_name": txn.category.name if txn.category else None,
                    "category_group_name": txn.category.group.name if txn.category and txn.category.group else None,
                    "payee_name": txn.payee_name,
                    "notes": txn.notes,
                    "amount": txn.amount,
                    "date": txn.date.isoformat() if txn.date else None,
                    "cleared": txn.cleared,
                    "pending": txn.pending,
                    "transfer_id": txn.transfer_id,
                    "import_id": txn.import_id,
                    "created_at": txn.created_at.isoformat() if txn.created_at else None,
                    "updated_at": txn.updated_at.isoformat() if txn.updated_at else None,
                })
            
            return {
                "transactions": results,
                "total": total,
                "page": page,
                "page_size": page_size,
                "total_pages": math.ceil(total / page_size) if total > 0 else 0,
            }
    
    def get_transaction(self, transaction_id: int) -> Optional[Dict[str, Any]]:
        with Session(engine) as session:
            txn = session.get(Transaction, transaction_id)
            if not txn:
                return None
            
            return {
                "id": txn.id,
                "actual_id": txn.actual_id,
                "account_id": txn.account_id,
                "account_name": txn.account.name if txn.account else None,
                "category_id": txn.category_id,
                "category_name": txn.category.name if txn.category else None,
                "category_group_name": txn.category.group.name if txn.category and txn.category.group else None,
                "payee_name": txn.payee_name,
                "notes": txn.notes,
                "amount": txn.amount,
                "date": txn.date.isoformat() if txn.date else None,
                "cleared": txn.cleared,
                "pending": txn.pending,
                "transfer_id": txn.transfer_id,
                "import_id": txn.import_id,
                "created_at": txn.created_at.isoformat() if txn.created_at else None,
                "updated_at": txn.updated_at.isoformat() if txn.updated_at else None,
            }
    
    def update_transaction(
        self,
        transaction_id: int,
        category_id: Optional[int] = None,
        payee_name: Optional[str] = None,
        notes: Optional[str] = None,
        amount: Optional[int] = None,
        date: Optional[date] = None,
        cleared: Optional[str] = None,
        pending: Optional[bool] = None,
    ) -> Optional[Dict[str, Any]]:
        with Session(engine) as session:
            txn = session.get(Transaction, transaction_id)
            if not txn:
                return None
            
            # Track changes for offline sync
            changes = {}
            
            if category_id is not None and category_id != txn.category_id:
                changes["category_id"] = category_id
                txn.category_id = category_id
            if payee_name is not None and payee_name != txn.payee_name:
                changes["payee_name"] = payee_name
                txn.payee_name = payee_name
            if notes is not None and notes != txn.notes:
                changes["notes"] = notes
                txn.notes = notes
            if amount is not None and amount != txn.amount:
                changes["amount"] = amount
                txn.amount = amount
            if date is not None and date != txn.date:
                changes["date"] = date.isoformat() if isinstance(date, date) else date
                txn.date = date
            if cleared is not None and cleared != txn.cleared:
                changes["cleared"] = cleared
                txn.cleared = cleared
            if pending is not None and pending != txn.pending:
                changes["pending"] = pending
                txn.pending = pending
            
            if changes:
                txn.updated_at = datetime.utcnow()
                session.add(txn)
                session.commit()
                session.refresh(txn)
                
                # Queue for offline sync
                asyncio.create_task(queue_offline_mutation(
                    user_id=self.user_id,
                    entity_type="transaction",
                    entity_id=txn.actual_id,
                    action="update",
                    payload={"id": txn.actual_id, **changes}
                ))
            
            return self.get_transaction(transaction_id)
    
    def bulk_categorize(self, transaction_ids: List[int], category_id: int) -> int:
        with Session(engine) as session:
            updated = 0
            for txn_id in transaction_ids:
                txn = session.get(Transaction, txn_id)
                if txn and txn.category_id != category_id:
                    txn.category_id = category_id
                    txn.updated_at = datetime.utcnow()
                    session.add(txn)
                    updated += 1
                    
                    # Queue for offline sync
                    asyncio.create_task(queue_offline_mutation(
                        user_id=self.user_id,
                        entity_type="transaction",
                        entity_id=txn.actual_id,
                        action="update",
                        payload={"id": txn.actual_id, "category_id": category_id}
                    ))
            
            session.commit()
            return updated
    
    def get_monthly_summary(self, year: int, month: int) -> Dict[str, Any]:
        """Get transaction summary for a month (for budget calculations)."""
        start_date = date(year, month, 1)
        if month == 12:
            end_date = date(year + 1, 1, 1)
        else:
            end_date = date(year, month + 1, 1)
        
        with Session(engine) as session:
            # Get spending by category
            query = select(
                Category.id,
                Category.name,
                CategoryGroup.name.label("group_name"),
                CategoryGroup.is_income,
                func.sum(Transaction.amount).label("total"),
                func.count(Transaction.id).label("count")
            ).join(Transaction, Transaction.category_id == Category.id)\
             .join(CategoryGroup, Category.group_id == CategoryGroup.id)\
             .where(
                 Transaction.date >= start_date,
                 Transaction.date < end_date,
                 Transaction.amount < 0  # Only expenses
             ).group_by(Category.id, Category.name, CategoryGroup.name, CategoryGroup.is_income)
            
            results = session.exec(query).all()
            
            spending_by_category = []
            for row in results:
                spending_by_category.append({
                    "category_id": row.id,
                    "category_name": row.name,
                    "group_name": row.group_name,
                    "is_income": row.is_income,
                    "amount": abs(row.total),
                    "count": row.count,
                })
            
            return {
                "month": f"{year}-{month:02d}",
                "spending_by_category": spending_by_category,
            }
    
    def get_uncategorized_count(self) -> int:
        with Session(engine) as session:
            return session.exec(
                select(func.count(Transaction.id)).where(Transaction.category_id.is_(None))
            ).one()
