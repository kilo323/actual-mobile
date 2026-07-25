from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
from app.database import create_db_and_tables, session_scope
from app.api import auth, transactions, budgets, reports, accounts, sync, partials, categories
from datetime import datetime
import os
import logging

logger = logging.getLogger(__name__)


def seed_admin_user():
    """Create default admin user and Actual credentials if they don't exist."""
    from app.services.auth_service import (
        create_user, get_user_by_email, save_actual_credentials, get_actual_credentials,
    )
    from app.models import User

    admin_email = os.getenv("ADMIN_EMAIL", "admin@example.com")
    admin_password = os.getenv("ADMIN_PASSWORD", "admin123!")
    actual_url = os.getenv("ACTUAL_API_URL", "http://actual-server:5006")
    actual_password = os.getenv("ACTUAL_API_PASSWORD", "")
    actual_budget_id = os.getenv("ACTUAL_BUDGET_ID", "") or None

    # --- Create or find admin user ---
    existing = get_user_by_email(admin_email)
    if existing:
        user_id = existing.id
        logger.info(f"Admin user '{admin_email}' already exists.")
    else:
        user = create_user(
            email=admin_email,
            password=admin_password,
            full_name="Admin",
        )
        user_id = user.id
        with session_scope() as session:
            db_user = session.get(User, user.id)
            if db_user:
                db_user.is_superuser = True
                session.add(db_user)
                session.commit()
        logger.info(f"Admin user created: {admin_email}")

    # --- Auto-create Actual credentials from env vars ---
    if actual_password:
        existing_creds = get_actual_credentials(user_id)
        if not existing_creds:
            save_actual_credentials(
                user_id=user_id,
                actual_url=actual_url,
                password=actual_password,
                budget_id=actual_budget_id,
            )
            logger.info(f"Actual credentials saved for {admin_email} (url={actual_url})")
        else:
            logger.info(f"Actual credentials already exist for {admin_email}")
    else:
        logger.warning("ACTUAL_API_PASSWORD not set — skipping Actual credentials setup.")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: create database tables and seed admin user
    create_db_and_tables()
    _migrate_sync_log_table()
    seed_admin_user()
    yield
    # Shutdown: cleanup


def _migrate_sync_log_table():
    """Drop and recreate sync_log table if it has the old schema."""
    from app.database import engine
    try:
        with engine.connect() as conn:
            result = conn.exec_driver_sql("PRAGMA table_info(sync_log)")
            columns = [row[1] for row in result.fetchall()]
            if "accounts_synced" not in columns and "entity_type" in columns:
                logger.info("Migrating sync_log table to new schema...")
                conn.exec_driver_sql("DROP TABLE IF EXISTS sync_log")
                conn.exec_driver_sql("DROP TABLE IF EXISTS offline_mutation")
                from app.models.sync import SyncLog, OfflineMutation
                from sqlmodel import SQLModel
                SQLModel.metadata.create_all(conn, tables=[SyncLog.__table__, OfflineMutation.__table__])
                conn.commit()
                logger.info("sync_log table migrated successfully.")
    except Exception as e:
        logger.warning(f"Sync log migration skipped: {e}")


app = FastAPI(
    title="Actual Frontend",
    description="Self-hosted mobile-first frontend for Actual Budget",
    version="0.1.0",
    lifespan=lifespan,
)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Configure for production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount static files
static_dir = os.path.join(os.path.dirname(__file__), "..", "static")
if os.path.exists(static_dir):
    app.mount("/static", StaticFiles(directory=static_dir), name="static")

# Templates
templates_dir = os.path.join(os.path.dirname(__file__), "..", "templates")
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

# Include API routers
app.include_router(auth.router)
app.include_router(transactions.router)
app.include_router(budgets.router)
app.include_router(reports.router)
app.include_router(accounts.router)
app.include_router(sync.router)
app.include_router(partials.router)
app.include_router(categories.router)


@app.get("/")
async def root(request: Request):
    """Serve the main page."""
    return templates.TemplateResponse("index.html", {"request": request})


@app.get("/health")
async def health_check():
    """Health check endpoint."""
    return {"status": "healthy"}
