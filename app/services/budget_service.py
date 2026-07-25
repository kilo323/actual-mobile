from datetime import date
from typing import Optional, List, Dict, Any
from sqlmodel import Session, select, func
from app.models import Budget, BudgetItem, Category, CategoryGroup, Transaction, Account
from app.database import engine
from app.services.sync_service import queue_offline_mutation
import asyncio


class BudgetService:
    def __init__(self, user_id: int):
        self.user_id = user_id
    
    def get_budgets(self) -> List[Dict[str, Any]]:
        """Get list of available budget months."""
        with Session(engine) as session:
            budgets = session.exec(
                select(Budget).order_by(Budget.month.desc())
            ).all()
            
            return [
                {
                    "id": b.id,
                    "actual_id": b.actual_id,
                    "name": b.name,
                    "month": b.month,
                    "created_at": b.created_at.isoformat() if b.created_at else None,
                }
                for b in budgets
            ]
    
    def get_budget(self, month: str) -> Optional[Dict[str, Any]]:
        """Get full budget for a month."""
        with Session(engine) as session:
            budget = session.exec(
                select(Budget).where(Budget.month == month)
            ).first()
            
            if not budget:
                return None
            
            items = session.exec(
                select(BudgetItem).where(BudgetItem.budget_id == budget.id)
            ).all()
            
            return {
                "id": budget.id,
                "actual_id": budget.actual_id,
                "name": budget.name,
                "month": budget.month,
                "items": [
                    {
                        "id": item.id,
                        "category_id": item.category_id,
                        "budgeted": item.budgeted,
                        "spent": item.spent,
                    }
                    for item in items
                ],
            }
    
    def get_envelope_view(self, month: str) -> Dict[str, Any]:
        """Get envelope view: budgeted vs spent per category."""
        with Session(engine) as session:
            budget = session.exec(
                select(Budget).where(Budget.month == month)
            ).first()
            
            if not budget:
                return {
                    "month": month,
                    "income_envelopes": [],
                    "expense_envelopes": [],
                    "total_budgeted_income": 0,
                    "total_spent_income": 0,
                    "total_budgeted_expense": 0,
                    "total_spent_expense": 0,
                }
            
            # Get budget items with category info
            items = session.exec(
                select(BudgetItem, Category, CategoryGroup)
                .join(Category, BudgetItem.category_id == Category.id)
                .join(CategoryGroup, Category.group_id == CategoryGroup.id)
                .where(BudgetItem.budget_id == budget.id)
                .order_by(CategoryGroup.is_income.desc(), CategoryGroup.sort_order, Category.sort_order)
            ).all()
            
            income_envelopes = []
            expense_envelopes = []
            total_budgeted_income = 0
            total_spent_income = 0
            total_budgeted_expense = 0
            total_spent_expense = 0
            
            for item, category, group in items:
                envelope = {
                    "category_id": category.id,
                    "category_name": category.name,
                    "category_group_name": group.name,
                    "category_group_is_income": group.is_income,
                    "budgeted": item.budgeted,
                    "spent": item.spent,
                    "remaining": item.budgeted - item.spent,
                    "percent_used": (item.spent / item.budgeted * 100) if item.budgeted > 0 else 0,
                    "sort_order": group.sort_order * 100 + category.sort_order,
                }
                
                if group.is_income:
                    income_envelopes.append(envelope)
                    total_budgeted_income += item.budgeted
                    total_spent_income += item.spent
                else:
                    expense_envelopes.append(envelope)
                    total_budgeted_expense += item.budgeted
                    total_spent_expense += item.spent
            
            return {
                "month": month,
                "income_envelopes": income_envelopes,
                "expense_envelopes": expense_envelopes,
                "total_budgeted_income": total_budgeted_income,
                "total_spent_income": total_spent_income,
                "total_budgeted_expense": total_budgeted_expense,
                "total_spent_expense": total_spent_expense,
            }
    
    def update_budget_item(self, month: str, category_id: int, budgeted: int) -> Optional[Dict[str, Any]]:
        """Update budgeted amount for a category in a month."""
        with Session(engine) as session:
            budget = session.exec(
                select(Budget).where(Budget.month == month)
            ).first()
            
            if not budget:
                return None
            
            item = session.exec(
                select(BudgetItem).where(
                    BudgetItem.budget_id == budget.id,
                    BudgetItem.category_id == category_id
                )
            ).first()
            
            if not item:
                item = BudgetItem(
                    budget_id=budget.id,
                    category_id=category_id,
                    budgeted=budgeted,
                )
                session.add(item)
            else:
                item.budgeted = budgeted
            
            session.commit()
            session.refresh(item)
            
            # Queue for offline sync
            asyncio.create_task(queue_offline_mutation(
                user_id=self.user_id,
                entity_type="budget_item",
                entity_id=str(item.id),
                action="update",
                payload={"budget_id": budget.actual_id, "category_id": category_id, "budgeted": budgeted}
            ))
            
            return {
                "id": item.id,
                "budget_id": item.budget_id,
                "category_id": item.category_id,
                "budgeted": item.budgeted,
                "spent": item.spent,
            }
    
    def calculate_spent(self, month: str) -> Dict[int, int]:
        """Calculate actual spent per category for a month."""
        year, month_num = map(int, month.split("-"))
        start_date = date(year, month_num, 1)
        if month_num == 12:
            end_date = date(year + 1, 1, 1)
        else:
            end_date = date(year, month_num + 1, 1)
        
        with Session(engine) as session:
            results = session.exec(
                select(
                    Transaction.category_id,
                    func.sum(Transaction.amount).label("total")
                ).where(
                    Transaction.date >= start_date,
                    Transaction.date < end_date,
                    Transaction.amount < 0,  # Expenses only
                    Transaction.category_id.is_not(None)
                ).group_by(Transaction.category_id)
            ).all()
            
            return {row.category_id: abs(row.total) for row in results}
    
    def refresh_spent_amounts(self, month: str) -> int:
        """Recalculate and update spent amounts for all budget items in a month."""
        spent_by_category = self.calculate_spent(month)
        updated = 0
        
        with Session(engine) as session:
            budget = session.exec(
                select(Budget).where(Budget.month == month)
            ).first()
            
            if not budget:
                return 0
            
            items = session.exec(
                select(BudgetItem).where(BudgetItem.budget_id == budget.id)
            ).all()
            
            for item in items:
                spent = spent_by_category.get(item.category_id, 0)
                if item.spent != spent:
                    item.spent = spent
                    session.add(item)
                    updated += 1
            
            session.commit()
        
        return updated
