"""Create an admin account (the dashboard needs at least one to act as).

    python -m app.db.seed_admin --email you@example.com --name "Your Name" --role admin

Roles: admin (can do everything, approves corrections), reviewer (proposes corrections), handler (issues, alerts).
Safe to run twice: an existing email is left unchanged.
"""
import argparse

from sqlalchemy import func, select

from app.db.admin_models import ADMIN_ROLES, Admin
from app.db.session import SessionLocal
from app.services.admin import create_admin


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--email", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--role", choices=ADMIN_ROLES, default="admin")
    a = p.parse_args()
    with SessionLocal() as session, session.begin():
        existing = session.scalar(select(Admin).where(func.lower(Admin.email) == a.email.strip().lower()))
        if existing:
            print(f"already exists: id={existing.id} {existing.email} ({existing.role})")
            return
        admin = create_admin(session, a.email, a.name, a.role)
        print(f"created: id={admin.id} {admin.email} ({admin.role})")


if __name__ == "__main__":
    main()