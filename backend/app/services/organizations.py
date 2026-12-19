from uuid import UUID

from sqlalchemy.orm import Session

from app.core.security import AuthSettings
from app.models import Store
from app.repositories import inventory, organizations, procurement
from app.schemas.catalogue import (
    OrganizationPatch,
    OrganizationResponse,
    OrganizationsQuery,
    Page,
    StoreCreate,
    StorePatch,
    StoreResponse,
    StoresQuery,
)
from app.services.authorization import ORG, STORE
from app.services.catalogue_access import Conflict, apply_patch, mutation, scope


def list_organizations(
    db: Session, user_id: UUID, query: OrganizationsQuery
) -> Page[OrganizationResponse]:
    rows, total = organizations.organization_page(
        db, user_id, query, {role for role, grants in ORG.items() if "org.read" in grants}
    )
    return Page(
        items=[OrganizationResponse.model_validate(row) for row in rows],
        total=total,
        limit=query.limit,
        offset=query.offset,
    )


def get_organization(db: Session, user_id: UUID, org_id: UUID) -> OrganizationResponse:
    access = scope(db, user_id, org_id)
    access.require_org("org.read")
    return OrganizationResponse.model_validate(access.organization)


def update_organization(
    db: Session, cfg: AuthSettings, token: str, org_id: UUID, body: OrganizationPatch
) -> OrganizationResponse:
    with mutation(db, cfg, token, org_id) as access:
        access.require_org("org.manage")
        apply_patch(access.organization, body)
        db.flush()
        return OrganizationResponse.model_validate(access.organization)


def list_stores(
    db: Session, user_id: UUID, org_id: UUID, query: StoresQuery
) -> Page[StoreResponse]:
    access = scope(db, user_id, org_id)
    access.require_org("org.read")
    if query.status != "active":
        access.require_org("org.manage")
    rows, total = organizations.store_page(
        db,
        org_id,
        user_id,
        query,
        {role for role, grants in ORG.items() if "org.read" in grants},
        {role for role, grants in STORE.items() if "store.read" in grants},
        {role for role, grants in ORG.items() if "org.manage" in grants},
    )
    return Page(
        items=[StoreResponse.model_validate(row) for row in rows],
        total=total,
        limit=query.limit,
        offset=query.offset,
    )


def create_store(
    db: Session, cfg: AuthSettings, token: str, org_id: UUID, body: StoreCreate
) -> StoreResponse:
    with mutation(db, cfg, token, org_id) as access:
        access.require_org("org.manage")
        row = Store(organization_id=org_id, **body.model_dump())
        db.add(row)
        db.flush()
        return StoreResponse.model_validate(row)


def get_store(
    db: Session, user_id: UUID, org_id: UUID, store_id: UUID, *, include_inactive: bool
) -> StoreResponse:
    access = scope(db, user_id, org_id, store_id)
    if include_inactive:
        access.require_org("org.manage")
    row = access.visible_store(organizations.store(db, org_id, store_id), inspect=include_inactive)
    return StoreResponse.model_validate(row)


def update_store(
    db: Session, cfg: AuthSettings, token: str, org_id: UUID, store_id: UUID, body: StorePatch
) -> StoreResponse:
    with mutation(db, cfg, token, org_id, store_id) as access:
        row = access.visible_store(organizations.store(db, org_id, store_id, lock=True))
        access.require_store("store.manage")
        apply_patch(row, body)
        db.flush()
        return StoreResponse.model_validate(row)


def deactivate_store(
    db: Session, cfg: AuthSettings, token: str, org_id: UUID, store_id: UUID
) -> None:
    with mutation(db, cfg, token, org_id, store_id) as access:
        row = access.visible_store(
            organizations.store(db, org_id, store_id, lock=True), inspect=True
        )
        access.require_org("org.manage")
        if row.is_active and inventory.has_stock(db, org_id, store_id=store_id):
            raise Conflict("store_has_stock", "Store has positive physical inventory")
        if row.is_active and procurement.blocks_store(db, org_id, store_id):
            raise Conflict("store_has_open_orders", "Store has open purchase orders")
        row.is_active = False
