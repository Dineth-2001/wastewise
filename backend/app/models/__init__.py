"""Register the domain models with Alembic's shared metadata."""

from app.models.auth import AuthSession, RefreshToken
from app.models.inventory import (
    InventoryBatch,
    InventoryBatchLifecycleRequest,
    InventoryBatchStatusEvent,
    InventoryMovement,
    InventoryReceipt,
)
from app.models.organization import Organization, Store
from app.models.procurement import PurchaseOrder, PurchaseOrderItem, Supplier, SupplierProduct
from app.models.product import Category, Product, StoreProduct
from app.models.sales import Sale, SaleAllocation, SaleItem
from app.models.user import OrganizationMembership, StoreMembership, User
from app.models.waste import WasteRecord

__all__ = [
    "AuthSession",
    "RefreshToken",
    "Category",
    "InventoryBatch",
    "InventoryBatchLifecycleRequest",
    "InventoryBatchStatusEvent",
    "InventoryMovement",
    "InventoryReceipt",
    "Organization",
    "OrganizationMembership",
    "Product",
    "PurchaseOrder",
    "PurchaseOrderItem",
    "Sale",
    "SaleAllocation",
    "SaleItem",
    "Store",
    "StoreMembership",
    "StoreProduct",
    "Supplier",
    "SupplierProduct",
    "User",
    "WasteRecord",
]
