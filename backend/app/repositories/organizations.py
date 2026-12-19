from uuid import UUID

from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.orm import Session

from app.models import Organization, OrganizationMembership, Store, StoreMembership
from app.repositories.pages import Eligible, fetch_page, search
from app.schemas.catalogue import OrganizationsQuery, StoresQuery


def active_org_grant(org_id: UUID, user_id: UUID, roles: set[str]) -> ColumnElement[bool]:
    return (
        select(OrganizationMembership.user_id)
        .join(Organization, Organization.id == OrganizationMembership.organization_id)
        .where(
            Organization.id == org_id,
            Organization.is_active,
            OrganizationMembership.user_id == user_id,
            OrganizationMembership.role.in_(roles),
        )
        .exists()
    )


def active_store_grant(
    org_id: UUID, store_id: UUID, user_id: UUID, store_roles: set[str]
) -> ColumnElement[bool]:
    store_grant = (
        select(StoreMembership.user_id)
        .where(
            StoreMembership.organization_id == org_id,
            StoreMembership.store_id == store_id,
            StoreMembership.user_id == user_id,
            StoreMembership.role.in_(store_roles),
        )
        .exists()
    )
    return (
        select(Store.id)
        .join(Organization, Organization.id == Store.organization_id)
        .join(OrganizationMembership, OrganizationMembership.organization_id == Organization.id)
        .where(
            Store.organization_id == org_id,
            Store.id == store_id,
            Store.is_active,
            Organization.is_active,
            OrganizationMembership.user_id == user_id,
            or_(OrganizationMembership.role == "organization_admin", store_grant),
        )
        .exists()
    )


def organization_membership(
    db: Session, org_id: UUID, user_id: UUID, *, lock: bool = False
) -> str | None:
    statement = select(OrganizationMembership.role).where(
        OrganizationMembership.organization_id == org_id,
        OrganizationMembership.user_id == user_id,
    )
    return db.scalar(statement.with_for_update(read=True) if lock else statement)


def store_membership(
    db: Session, org_id: UUID, store_id: UUID, user_id: UUID, *, lock: bool = False
) -> str | None:
    statement = select(StoreMembership.role).where(
        StoreMembership.organization_id == org_id,
        StoreMembership.store_id == store_id,
        StoreMembership.user_id == user_id,
    )
    return db.scalar(statement.with_for_update(read=True) if lock else statement)


def organization(db: Session, org_id: UUID, *, lock: bool = False) -> Organization | None:
    statement = select(Organization).where(Organization.id == org_id, Organization.is_active)
    if lock:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    return db.scalar(statement)


def lock_shared_organization(db: Session, org_id: UUID) -> Organization | None:
    return db.scalar(
        select(Organization)
        .where(Organization.id == org_id, Organization.is_active)
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    )


def store(db: Session, org_id: UUID, store_id: UUID, *, lock: bool = False) -> Store | None:
    statement = select(Store).where(Store.organization_id == org_id, Store.id == store_id)
    if lock:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    return db.scalar(statement)


def organization_page(
    db: Session, user_id: UUID, query: OrganizationsQuery, read_roles: set[str]
) -> tuple[list[Organization], int]:
    sort = {"name": func.lower(Organization.name), "created_at": Organization.created_at}[
        query.sort
    ]
    eligible: Eligible = (
        select(Organization.id, sort.label("sort_key"))
        .join(OrganizationMembership, OrganizationMembership.organization_id == Organization.id)
        .where(
            Organization.is_active,
            OrganizationMembership.user_id == user_id,
            OrganizationMembership.role.in_(read_roles),
        )
    )
    if query.business_type is not None:
        eligible = eligible.where(Organization.business_type == query.business_type)
    if query.q is not None:
        eligible = eligible.where(search(query.q, Organization.name))
    return fetch_page(db, Organization, Organization.id, eligible, query)


def store_page(
    db: Session,
    org_id: UUID,
    user_id: UUID,
    query: StoresQuery,
    read_roles: set[str],
    store_read_roles: set[str],
    manage_roles: set[str],
) -> tuple[list[Store], int]:
    sort = {
        "name": func.lower(Store.name),
        "code": Store.code,
        "created_at": Store.created_at,
    }[query.sort]
    eligible: Eligible = (
        select(Store.id, sort.label("sort_key"))
        .join(Organization, Organization.id == Store.organization_id)
        .join(OrganizationMembership, OrganizationMembership.organization_id == Organization.id)
        .where(
            Store.organization_id == org_id,
            Organization.is_active,
            OrganizationMembership.user_id == user_id,
            OrganizationMembership.role.in_(read_roles),
        )
    )
    if query.status == "active":
        store_grant = (
            select(StoreMembership.user_id)
            .where(
                StoreMembership.organization_id == Store.organization_id,
                StoreMembership.store_id == Store.id,
                StoreMembership.user_id == user_id,
                StoreMembership.role.in_(store_read_roles),
            )
            .exists()
        )
        eligible = eligible.where(
            Store.is_active,
            or_(OrganizationMembership.role == "organization_admin", store_grant),
        )
    else:
        eligible = eligible.where(OrganizationMembership.role.in_(manage_roles))
        if query.status == "inactive":
            eligible = eligible.where(Store.is_active.is_(False))
    if query.q is not None:
        eligible = eligible.where(search(query.q, Store.name, Store.code))
    return fetch_page(db, Store, Store.id, eligible, query)
