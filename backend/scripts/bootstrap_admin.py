import argparse
import getpass
import re

from sqlalchemy import exists, select, text
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.security import passwords
from app.db.session import build_engine
from app.models import Organization, OrganizationMembership, User

# A small local screen for obvious choices; no network dependency.
BLOCKED = {
    "passwordpassword",
    "password123456789",
    "administrator123",
    "letmeinletmeinletmein",
    "qwertyuiopasdfgh",
    "1234567890123456",
}


def bootstrap(
    db: Session,
    *,
    organization: str,
    business_type: str,
    currency: str,
    name: str,
    email: str,
    password: str,
) -> None:
    email = email.strip().lower()
    if (
        not 15 <= len(password) <= 128
        or len(password.encode()) > 512
        or password.strip().casefold() in BLOCKED
        or len(set(password)) == 1
    ):
        raise ValueError("Choose a longer, less predictable password")
    if len(email) > 255 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise ValueError("Invalid email address")
    encoded = passwords.hash(password)
    with db.begin():
        db.execute(text("LOCK TABLE organizations, users IN SHARE ROW EXCLUSIVE MODE"))
        if db.scalar(select(exists().select_from(User))) or db.scalar(
            select(exists().select_from(Organization))
        ):
            raise ValueError("Bootstrap requires an empty installation")
        org = Organization(name=organization, business_type=business_type, currency_code=currency)
        admin = User(full_name=name, email=email, password_hash=encoded)
        db.add_all([org, admin])
        db.flush()
        db.add(
            OrganizationMembership(
                organization_id=org.id, user_id=admin.id, role="organization_admin"
            )
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Create the first organization and administrator")
    for key in ["organization", "business-type", "currency", "name", "email"]:
        parser.add_argument("--" + key, required=True)
    args = parser.parse_args()
    import sys

    if not sys.stdin.isatty():
        raise SystemExit("Interactive password prompt required")
    password = getpass.getpass("Administrator password: ")
    if password != getpass.getpass("Confirm password: "):
        raise SystemExit("Passwords do not match")
    try:
        engine = build_engine(Settings())
        try:
            with Session(engine) as db:
                bootstrap(db, **vars(args), password=password)
        finally:
            engine.dispose()
    except Exception:
        raise SystemExit(
            "Bootstrap refused. Check inputs, database access and installation state."
        ) from None


if __name__ == "__main__":
    main()
