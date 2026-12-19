import asyncio
from collections.abc import AsyncIterator
from datetime import date
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI, Request, Response
from pydantic import ValidationError

from app.api.v1.inventory import ReceivingRoute
from app.schemas.inventory import BODY_LIMIT, BatchCreate, ReceiptCreate
from app.services.catalogue_access import CatalogueError
from app.services.inventory import fingerprint, validate_batch


def test_streamed_cap_checks_actual_bytes_before_handler() -> None:
    app = FastAPI()
    called = False

    async def stub(request: Request) -> Response:
        nonlocal called
        called = True
        return Response(str(len(await request.body())))

    app.router.routes.append(ReceivingRoute("/receive", stub, methods=["POST"]))

    async def chunks(size: int) -> AsyncIterator[bytes]:
        yield b"x" * (BODY_LIMIT // 2)
        yield b"x" * (size - BODY_LIMIT // 2)

    async def verify() -> None:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            request = client.build_request("POST", "/receive", content=chunks(BODY_LIMIT + 1))
            assert "content-length" not in request.headers
            response = await client.send(request)
            assert response.status_code == 413
            assert response.json()["detail"]["code"] == "receipt_too_large"
            assert not called
            request = client.build_request(
                "POST", "/receive", content=chunks(BODY_LIMIT + 1), headers={"Content-Length": "1"}
            )
            assert (await client.send(request)).status_code == 413
            assert not called
            response = await client.post("/receive", content=chunks(BODY_LIMIT))
            assert response.status_code == 200 and response.text == str(BODY_LIMIT)

    asyncio.run(verify())


@pytest.mark.parametrize(
    "quantity", [1, 1.2, "0", "-1", "1.0001", "1e2", "Infinity", "100000000000"]
)
def test_invalid_receiving_quantity(quantity: object) -> None:
    with pytest.raises(ValidationError):
        BatchCreate.model_validate({"batch_number": "Lot", "quantity": quantity})


def test_fingerprint_preserves_duplicates_and_version() -> None:
    item, order = uuid4(), uuid4()
    original = {"batch_number": "Lot", "quantity": "1.0"}
    duplicate = original | {"quantity": "1.000", "expiry_date": None}
    body = ReceiptCreate.model_validate(
        {"items": [{"purchase_order_item_id": item, "batches": [original, duplicate]}]}
    )
    same = ReceiptCreate.model_validate(
        {
            "notes": None,
            "delivery_reference": None,
            "items": [
                {
                    "purchase_order_item_id": item,
                    "batches": [duplicate, original | {"batch_number": " Lot "}],
                },
            ],
        }
    )
    fewer = ReceiptCreate.model_validate(
        {"items": [{"purchase_order_item_id": item, "batches": [original]}]}
    )
    assert fingerprint(order, body) == fingerprint(order, same, version=1)
    assert fingerprint(order, body) != fingerprint(order, fewer)
    assert fingerprint(order, body) != fingerprint(uuid4(), body)
    with pytest.raises(RuntimeError, match="Unsupported"):
        fingerprint(order, body, version=2)


def test_receipt_group_and_total_limits() -> None:
    item = uuid4()
    batch = {"batch_number": "Lot", "quantity": "1"}
    entries = {"purchase_order_item_id": item, "batches": [batch]}
    for groups in (
        [entries, entries],
        [entries | {"batches": [batch] * 21}],
        [entries | {"purchase_order_item_id": uuid4()} for _ in range(51)],
        [entries | {"purchase_order_item_id": uuid4(), "batches": [batch] * 20} for _ in range(6)],
    ):
        with pytest.raises(ValidationError):
            ReceiptCreate.model_validate({"items": groups})


def test_optional_expiry_for_nonperishables_and_strict_manufacturing_date() -> None:
    today = date(2040, 1, 1)
    draft = BatchCreate.model_validate({"batch_number": "Nonperishable", "quantity": "1"})
    validate_batch(draft, "each", False, today)
    with pytest.raises(CatalogueError, match="require an expiry"):
        validate_batch(draft, "each", True, today)
    with pytest.raises(ValidationError, match="YYYY-MM-DD"):
        BatchCreate.model_validate(
            {"batch_number": "Lot", "quantity": "1", "manufactured_date": "2040-1-1"}
        )
