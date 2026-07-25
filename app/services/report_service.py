from datetime import date, datetime
from typing import List, Dict, Any, Optional
from sqlmodel import Session, select, func
from app.models import Transaction, Category, CategoryGroup, Account, Budget, BudgetItem
from app.database import engine
from collections import defaultdict


class ReportService:
    def __init__(self, user_id: int):
        self.user_id = user_id
    
    def spending_by_category(
        self,
        start_date: date,
        end_date: date,
        group_id: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        """Get spending breakdown by category."""
        with Session(engine) as session:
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
                 Transaction.date <= end_date,
                 Transaction.amount < 0  # Expenses only
             )
            
            if group_id:
                query = query.where(Category.group_id == group_id)
            
            query = query.group_by(Category.id, Category.name, CategoryGroup.name, CategoryGroup.is_income)
            results = session.exec(query).all()
            
            # Calculate total for percentages
            total = sum(abs(row.total) for row in results)
            
            return [
                {
                    "category_id": row.id,
                    "category_name": row.name,
                    "group_name": row.group_name,
                    "is_income": row.is_income,
                    "amount": abs(row.total),
                    "count": row.count,
                    "percentage": (abs(row.total) / total * 100) if total > 0 else 0,
                }
                for row in results
            ]
    
    def spending_trends(
        self,
        months: int = 12
    ) -> Dict[str, Any]:
        """Get month-over-month spending trends by category group."""
        with Session(engine) as session:
            # Get last N months of data
            end_date = date.today().replace(day=1)
            start_date = date(end_date.year, end_date.month - months + 1, 1) if end_date.month > months else date(end_date.year - 1, end_date.month - months + 13, 1)
            
            # Get all category groups
            groups = session.exec(
                select(CategoryGroup).order_by(CategoryGroup.is_income.desc(), CategoryGroup.sort_order)
            ).all()
            
            # Generate month labels
            month_labels = []
            current = start_date
            while current <= end_date:
                month_labels.append(current.strftime("%Y-%m"))
                if current.month == 12:
                    current = date(current.year + 1, 1, 1)
                else:
                    current = date(current.year, current.month + 1, 1)
            
            # Get spending per group per month
            results = session.exec(
                select(
                    CategoryGroup.id,
                    CategoryGroup.name,
                    CategoryGroup.is_income,
                    func.strftime("%Y-%m", Transaction.date).label("month"),
                    func.sum(Transaction.amount).label("total")
                ).join(Category, Category.group_id == CategoryGroup.id)\
                 .join(Transaction, Transaction.category_id == Category.id)\
                 .where(
                     Transaction.date >= start_date,
                     Transaction.date <= end_date,
                     Transaction.amount < 0
                 ).group_by(CategoryGroup.id, CategoryGroup.name, CategoryGroup.is_income, "month")
            ).all()
            
            # Organize data
            group_data = defaultdict(lambda: defaultdict(int))
            for row in results:
                group_data[row.id][row.month] = abs(row.total)
            
            datasets = []
            for group in groups:
                data = [group_data[group.id].get(month, 0) for month in month_labels]
                if any(d > 0 for d in data):  # Only include groups with data
                    datasets.append({
                        "label": group.name,
                        "is_income": group.is_income,
                        "data": data,
                        "backgroundColor": self._get_group_color(group.id, group.is_income),
                    })
            
            return {
                "months": [datetime.strptime(m, "%Y-%m").strftime("%b %Y") for m in month_labels],
                "datasets": datasets,
            }
    
    def income_vs_expense(self, months: int = 12) -> Dict[str, Any]:
        """Get monthly income vs expense."""
        with Session(engine) as session:
            end_date = date.today().replace(day=1)
            start_date = date(end_date.year, end_date.month - months + 1, 1) if end_date.month > months else date(end_date.year - 1, end_date.month - months + 13, 1)
            
            month_labels = []
            current = start_date
            while current <= end_date:
                month_labels.append(current.strftime("%Y-%m"))
                if current.month == 12:
                    current = date(current.year + 1, 1, 1)
                else:
                    current = date(current.year, current.month + 1, 1)
            
            results = session.exec(
                select(
                    func.strftime("%Y-%m", Transaction.date).label("month"),
                    func.sum(Transaction.amount).label("total"),
                    func.sum(func.CASE((Transaction.amount > 0, Transaction.amount), else_=0)).label("income"),
                    func.sum(func.CASE((Transaction.amount < 0, Transaction.amount), else_=0)).label("expense")
                ).where(
                    Transaction.date >= start_date,
                    Transaction.date <= end_date
                ).group_by("month")
            ).all()
            
            month_data = {row.month: {"income": row.income or 0, "expense": abs(row.expense or 0)} for row in results}
            
            income_data = [month_data.get(m, {}).get("income", 0) for m in month_labels]
            expense_data = [month_data.get(m, {}).get("expense", 0) for m in month_labels]
            net_data = [income_data[i] - expense_data[i] for i in range(len(income_data))]
            
            return {
                "months": [datetime.strptime(m, "%Y-%m").strftime("%b %Y") for m in month_labels],
                "income": income_data,
                "expense": expense_data,
                "net": net_data,
            }
    
    def net_worth(self, months: int = 24) -> Dict[str, Any]:
        """Get net worth over time (account balances)."""
        with Session(engine) as session:
            end_date = date.today().replace(day=1)
            start_date = date(end_date.year, end_date.month - months + 1, 1) if end_date.month > months else date(end_date.year - 1, end_date.month - months + 13, 1)
            
            month_labels = []
            current = start_date
            while current <= end_date:
                month_labels.append(current.strftime("%Y-%m"))
                if current.month == 12:
                    current = date(current.year + 1, 1, 1)
                else:
                    current = date(current.year, current.month + 1, 1)
            
            # Get account balances over time (simplified - using current balances)
            accounts = session.exec(select(Account).where(Account.closed == False)).all()
            
            assets_data = []
            liabilities_data = []
            
            for account in accounts:
                if account.type in ["checking", "savings", "investment", "cash"]:
                    assets_data.append({
                        "name": account.name,
                        "type": account.type,
                        "balance": account.balance,
                    })
                elif account.type in ["credit", "loan", "mortgage"]:
                    liabilities_data.append({
                        "name": account.name,
                        "type": account.type,
                        "balance": abs(account.balance),
                    })
            
            total_assets = sum(a["balance"] for a in assets_data)
            total_liabilities = sum(l["balance"] for l in liabilities_data)
            
            # For historical data, we'd need balance history - simplified for now
            return {
                "months": [datetime.strptime(m, "%Y-%m").strftime("%b %Y") for m in month_labels],
                "assets": [total_assets] * len(month_labels),
                "liabilities": [total_liabilities] * len(month_labels),
                "net_worth": [total_assets - total_liabilities] * len(month_labels),
                "current_assets": assets_data,
                "current_liabilities": liabilities_data,
            }
    
    def budget_variance(self, month: str) -> List[Dict[str, Any]]:
        """Get budget vs actual for a month."""
        with Session(engine) as session:
            budget = session.exec(select(Budget).where(Budget.month == month)).first()
            if not budget:
                return []
            
            items = session.exec(
                select(BudgetItem, Category, CategoryGroup)
                .join(Category, BudgetItem.category_id == Category.id)
                .join(CategoryGroup, Category.group_id == CategoryGroup.id)
                .where(BudgetItem.budget_id == budget.id)
            ).all()
            
            results = []
            for item, category, group in items:
                results.append({
                    "category_id": category.id,
                    "category_name": category.name,
                    "group_name": group.name,
                    "budgeted": item.budgeted,
                    "spent": item.spent,
                    "variance": item.budgeted - item.spent,
                    "percent_used": (item.spent / item.budgeted * 100) if item.budgeted > 0 else 0,
                })
            
            return results
    
    def category_detail(self, category_id: int, months: int = 12) -> Dict[str, Any]:
        """Get detailed view for a single category."""
        with Session(engine) as session:
            category = session.get(Category, category_id)
            if not category:
                return {}
            
            group = session.get(CategoryGroup, category.group_id)
            
            end_date = date.today().replace(day=1)
            start_date = date(end_date.year, end_date.month - months + 1, 1) if end_date.month > months else date(end_date.year - 1, end_date.month - months + 13, 1)
            
            # Monthly spending
            monthly_results = session.exec(
                select(
                    func.strftime("%Y-%m", Transaction.date).label("month"),
                    func.sum(Transaction.amount).label("total"),
                    func.count(Transaction.id).label("count")
                ).where(
                    Transaction.category_id == category_id,
                    Transaction.date >= start_date,
                    Transaction.date <= end_date
                ).group_by("month")
            ).all()
            
            month_labels = []
            current = start_date
            while current <= end_date:
                month_labels.append(current.strftime("%Y-%m"))
                if current.month == 12:
                    current = date(current.year + 1, 1, 1)
                else:
                    current = date(current.year, current.month + 1, 1)
            
            month_data = {row.month: {"amount": abs(row.total or 0), "count": row.count or 0} for row in monthly_results}
            
            monthly_spending = [
                {
                    "month": datetime.strptime(m, "%Y-%m").strftime("%b %Y"),
                    "amount": month_data.get(m, {}).get("amount", 0),
                    "count": month_data.get(m, {}).get("count", 0),
                }
                for m in month_labels
            ]
            
            # Recent transactions
            transactions = session.exec(
                select(Transaction, Account)
                .join(Account, Transaction.account_id == Account.id)
                .where(Transaction.category_id == category_id)
                .order_by(Transaction.date.desc())
                .limit(50)
            ).all()
            
            return {
                "category_id": category.id,
                "category_name": category.name,
                "group_name": group.name if group else "Unknown",
                "is_income": category.is_income,
                "monthly_spending": monthly_spending,
                "transactions": [
                    {
                        "id": t.id,
                        "actual_id": t.actual_id,
                        "account_name": a.name,
                        "payee_name": t.payee_name,
                        "notes": t.notes,
                        "amount": t.amount,
                        "date": t.date.isoformat(),
                        "cleared": t.cleared,
                    }
                    for t, a in transactions
                ],
            }
    
    def _get_group_color(self, group_id: int, is_income: bool) -> str:
        """Generate consistent color for category group."""
        colors_income = ["#10b981", "#059669", "#047857", "#065f46"]
        colors_expense = ["#ef4444", "#f97316", "#eab308", "#8b5cf6", "#ec4899", "#06b6d4", "#84cc16", "#f43f5e"]
        idx = group_id % len(colors_income if is_income else colors_expense)
        return colors_income[idx] if is_income else colors_expense[idx]
