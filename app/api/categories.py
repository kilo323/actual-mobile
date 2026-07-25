"""Categories API routes for frontend HTMX usage."""
from fastapi import APIRouter, Depends, Response
from sqlmodel import Session, select
from app.api.deps import get_current_user
from app.models import User, Category, CategoryGroup
from app.database import engine

router = APIRouter(prefix="/api/categories", tags=["categories"])


@router.get("")
def list_categories(current_user: User = Depends(get_current_user)):
    """Return all categories grouped by category group for the quick categorize dropdown.

    Used by HTMX to populate the 'Categorize' dropdown in transactions partial.
    Returns HTML that gets swapped into innerHTML.
    """
    with Session(engine) as session:
        categories = session.exec(
            select(Category, CategoryGroup)
            .join(CategoryGroup, Category.group_id == CategoryGroup.id)
            .order_by(CategoryGroup.sort_order, Category.sort_order)
        ).all()

    # Group categories by group name
    groups: dict[str, list[dict]] = {}
    for category, group in categories:
        if group.name not in groups:
            groups[group.name] = []
        groups[group.name].append({
            "id": category.id,
            "name": category.name,
            "is_income": category.is_income,
        })

    # Build HTML
    html_parts = []
    for group_name, cats in groups.items():
        html_parts.append(f'<div class="text-xs font-semibold text-surface-400 px-2 py-1">{group_name}</div>')
        for cat in cats:
            html_parts.append(
                f'<button onclick="categorizeTransaction({cat["id"]}, \'{cat["name"].replace(chr(39), chr(92)+chr(39))}\')" '
                f'class="w-full text-left px-3 py-1.5 text-xs rounded hover:bg-surface-100 dark:hover:bg-surface-700">'
                f'{cat["name"]}</button>'
            )

    if not html_parts:
        html_parts.append('<div class="px-3 py-2 text-xs text-surface-400">No categories available</div>')

    return "\n".join(html_parts)
