"""Initialize database and create admin user."""
import sys
import os

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import create_db_and_tables, session_scope
from app.services.auth_service import create_user, get_user_by_email
from app.config import get_settings


def init_database():
    """Create database tables."""
    print("Creating database tables...")
    create_db_and_tables()
    print("Database tables created.")


def create_admin_user():
    """Create default admin user."""
    settings = get_settings()
    
    # Default admin credentials
    admin_email = os.getenv("ADMIN_EMAIL", "admin@example.com")
    admin_password = os.getenv("ADMIN_PASSWORD", "admin123!")
    
    existing = get_user_by_email(admin_email)
    if existing:
        print(f"Admin user '{admin_email}' already exists.")
        return
    
    user = create_user(
        email=admin_email,
        password=admin_password,
        full_name="Admin",
    )
    # Mark as superuser
    with session_scope() as session:
        from app.models import User
        db_user = session.get(User, user.id)
        if db_user:
            db_user.is_superuser = True
            session.add(db_user)
            session.commit()
    
    print(f"Admin user created: {admin_email}")
    print(f"Password: {admin_password}")
    print("⚠️  Change this password after first login!")


if __name__ == "__main__":
    init_database()
    create_admin_user()
    print("\nInitialization complete!")
    print("Start the app with: docker-compose up -d")
