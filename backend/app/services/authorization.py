from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Organization, OrganizationMembership, Store, StoreMembership, User
from app.schemas.auth import OrgGrant, Profile, StoreGrant

ORG_ALL = frozenset(
    {
        "org.read",
        "org.manage",
        "org.members.manage",
        "org.catalog.read",
        "org.catalog.write",
        "org.suppliers.read",
        "org.suppliers.write",
        "org.analytics.read",
    }
)
ORG = {
    "organization_admin": ORG_ALL,
    "member": {"org.read", "org.catalog.read"},
    "analyst": {"org.read", "org.catalog.read", "org.analytics.read"},
}
STORE_ALL = frozenset(
    {
        "store.read",
        "store.manage",
        "store.catalog.read",
        "store.catalog.write",
        "store.inventory.read",
        "store.inventory.receive",
        "store.inventory.adjust",
        "store.sales.read",
        "store.sales.record",
        "store.waste.read",
        "store.waste.record",
        "store.procurement.read",
        "store.procurement.write",
        "store.analytics.read",
        "store.forecasts.read",
        "store.recommendations.read",
        "store.recommendations.approve",
    }
)
STORE = {
    "store_manager": STORE_ALL,
    "inventory_staff": frozenset(
        {
            "store.read",
            "store.catalog.read",
            "store.inventory.read",
            "store.inventory.receive",
            "store.sales.read",
            "store.sales.record",
            "store.waste.read",
            "store.waste.record",
            "store.procurement.read",
        }
    ),
    "analyst": frozenset(
        {
            "store.read",
            "store.catalog.read",
            "store.inventory.read",
            "store.sales.read",
            "store.waste.read",
            "store.analytics.read",
            "store.forecasts.read",
            "store.recommendations.read",
        }
    ),
}


class ScopeHidden(Exception):
    pass


class Forbidden(Exception):
    pass


def authorize(
    db: Session, user: User, organization_id: UUID, permission: str, store_id: UUID | None = None
) -> None:
    org_role = db.scalar(
        select(OrganizationMembership.role)
        .join(Organization)
        .where(
            Organization.id == organization_id,
            Organization.is_active,
            OrganizationMembership.user_id == user.id,
        )
    )
    if not org_role:
        raise ScopeHidden
    if store_id is None:
        allowed = ORG.get(org_role, set())
    else:
        exists = db.scalar(
            select(Store.id).where(
                Store.id == store_id, Store.organization_id == organization_id, Store.is_active
            )
        )
        if not exists:
            raise ScopeHidden
        if org_role == "organization_admin":
            allowed = STORE_ALL
        else:
            role = db.scalar(
                select(StoreMembership.role).where(
                    StoreMembership.store_id == store_id,
                    StoreMembership.organization_id == organization_id,
                    StoreMembership.user_id == user.id,
                )
            )
            if not role:
                raise ScopeHidden
            allowed = STORE.get(role, set())
    if permission not in allowed:
        raise Forbidden


def profile(db: Session, user: User) -> Profile:
    orgs = db.execute(
        select(Organization.id, Organization.name, OrganizationMembership.role)
        .join(OrganizationMembership)
        .where(OrganizationMembership.user_id == user.id, Organization.is_active)
        .order_by(Organization.id)
    )
    stores = db.execute(
        select(Store.organization_id, Store.id, Store.name, StoreMembership.role)
        .join(StoreMembership)
        .join(Organization, Store.organization_id == Organization.id)
        .where(StoreMembership.user_id == user.id, Store.is_active, Organization.is_active)
        .order_by(Store.organization_id, Store.id)
    )
    return Profile(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        organizations=[OrgGrant(organization_id=i, name=n, role=r) for i, n, r in orgs],
        stores=[StoreGrant(organization_id=o, store_id=i, name=n, role=r) for o, i, n, r in stores],
    )
