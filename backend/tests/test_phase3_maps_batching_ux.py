"""Phase 3 regression tests: batch_scheduler $and query, GeoJSON geo_point validation, amounts.py alignment, and atomic admin remittance approvals."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch
from bson import ObjectId
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.auth.roles import ADMIN, CUSTOMER, DELIVERY_PARTNER
from app.auth.security import create_access_token
from app.payments.amounts import (
    MIN_DELIVERY_SUBTOTAL,
    PLATFORM_FEE_DELIVERY,
    PLATFORM_FEE_SMALL_CART,
    PLATFORM_FEE_TAKEAWAY,
    calculate_order_amounts,
)
from app.services.batch_scheduler import find_or_create_batch_for_order


@pytest.fixture
def client():
    return TestClient(app)


def _hdr(role: str, **extra):
    tok = create_access_token({"sub": extra.pop("sub", f"{role.lower()}_p3"), "role": role, **extra})
    return {"Authorization": f"Bearer {tok}"}


def test_batch_scheduler_preserves_both_delivery_and_canteen_or_conditions():
    """Query must combine delivery-type $or and canteen-identity $or inside $and (never overwrite)."""
    captured_queries = []

    mock_orders_col = MagicMock()

    async def fake_find_one(query):
        captured_queries.append(query)
        return None

    mock_orders_col.find_one = AsyncMock(side_effect=fake_find_one)
    mock_db = MagicMock()
    mock_db.__getitem__.return_value = mock_orders_col

    with patch("app.services.batch_scheduler.database", mock_db):
        res = asyncio.run(
            find_or_create_batch_for_order(
                {
                    "fulfillment_mode": "delivery",
                    "delivery_type": "HOSTEL_BATCH",
                    "hostel_block": "Hostel Block A",
                    "restaurant_email": "canteen@zeal.edu",
                    "batch_window_id": "SLOT_TEST_1",
                }
            )
        )

    assert res["batch_id"] is not None
    assert len(captured_queries) == 1
    q = captured_queries[0]
    assert "$and" in q
    assert "$or" not in q
    assert len(q["$and"]) == 2
    assert any("delivery_type" in str(cond) for cond in q["$and"])
    assert any("restaurant_email" in str(cond) for cond in q["$and"])


def test_post_orders_persists_geojson_geo_point_and_rejects_out_of_range(client):
    """POST /orders persists GeoJSON Point [lng, lat] and rejects out-of-range coordinates with 400/422."""
    cust_hdr = _hdr(CUSTOMER, phone="9876543210", email="student@zeal.edu")

    # 1. Valid coordinates build GeoJSON Point [lng, lat]
    valid_payload = {
        "restaurant_email": "canteen@campus.in",
        "customer_name": "Student",
        "phone": "9876543210",
        "address": "Hostel Block A",
        "fulfillment_mode": "delivery",
        "payment_method": "online",
        "latitude": 18.4485,
        "longitude": 73.8267,
        "items": [{"id": "pasta_1", "name": "Pasta", "price": 50.0, "quantity": 1}],
        "total_amount": 82.05,
    }
    menu_col = MagicMock()
    menu_col.find_one = AsyncMock(return_value={"_id": "pasta_1", "name": "Pasta", "price": 50.0, "available": True})
    default_col = MagicMock()
    default_col.find_one = AsyncMock(return_value=None)
    mock_db = MagicMock()
    mock_db.__getitem__.side_effect = lambda name: menu_col if name == "menu" else default_col

    with patch("app.routes.order.database", mock_db), \
         patch("app.routes.order.create_order", AsyncMock(return_value=str(ObjectId()))) as mock_create, \
         patch("app.routes.order.schedule_notification", MagicMock()):
        resp = client.post("/orders", json=valid_payload, headers=cust_hdr)
        assert resp.status_code == 200, resp.text
        created = mock_create.call_args[0][0]
        assert created["delivery_address"]["geo_point"] == {
            "type": "Point",
            "coordinates": [73.8267, 18.4485],
        }

    # 2. Out-of-range latitude/longitude rejected (422 from Pydantic validator or 400 from handler)
    bad_payload = {
        **valid_payload,
        "latitude": 120.0,
        "longitude": 73.8267,
    }
    bad_resp = client.post("/orders", json=bad_payload, headers=cust_hdr)
    assert bad_resp.status_code in (400, 422), bad_resp.text


def test_amounts_py_aligned_with_pricing_engine_and_post_orders():
    """amounts.py matches pricingEngine.ts constants and delivery/takeaway totals."""
    assert MIN_DELIVERY_SUBTOTAL == 0.0
    assert PLATFORM_FEE_SMALL_CART == 3.0
    assert PLATFORM_FEE_DELIVERY == 3.0
    assert PLATFORM_FEE_TAKEAWAY == 2.0

    # Delivery: base 50 -> calibrated 61 + GST 3.05 + delivery 15 + platform 3 = 82.05
    d = calculate_order_amounts(
        items=[{"id": "1", "name": "Pasta", "price": 50.0, "quantity": 1}],
        delivery_type="HOSTEL_BATCH",
        payment_method="ONLINE",
    )
    assert d["app_subtotal"] == 61.0
    assert d["delivery_fee"] == 15.0
    assert d["platform_fee"] == 3.0
    assert d["gst_amount"] == 3.05
    assert d["total_payable"] == 82.05
    assert d["is_below_min_delivery"] is False

    # Takeaway: base 50 -> calibrated 61 + GST 3.05 + delivery 0 + platform 2 = 66.05
    t = calculate_order_amounts(
        items=[{"id": "1", "name": "Pasta", "price": 50.0, "quantity": 1}],
        delivery_type="COUNTER_TAKEAWAY",
        payment_method="ONLINE",
    )
    assert t["delivery_fee"] == 0.0
    assert t["platform_fee"] == 2.0
    assert t["total_payable"] == 66.05


def test_admin_remittance_approve_reject_atomic_and_requires_admin(client):
    """Admin remittance list/approve/reject require ADMIN, atomically prevent double-approval, and decrement CIH once."""
    remit_id = ObjectId()
    partner_id = ObjectId()

    # Non-admin denied
    runner_hdr = _hdr(DELIVERY_PARTNER, phone="9998887776", email="r@zeal.edu")
    assert client.get("/admin/remittances", headers=runner_hdr).status_code == 403
    assert client.post(f"/admin/remittances/{remit_id}/approve", headers=runner_hdr).status_code == 403
    assert client.post(f"/admin/remittances/{remit_id}/reject", headers=runner_hdr).status_code == 403

    admin_hdr = _hdr(ADMIN, email="admin@zeal.edu")

    remit_doc = {
        "_id": remit_id,
        "rider_id": str(partner_id),
        "phone": "9998887776",
        "amount": 300.0,
        "utr_number": "432198765432",
        "status": "PENDING_VERIFICATION",
    }
    partner_doc = {
        "_id": partner_id,
        "phone": "9998887776",
        "name": "Ravi Runner",
        "cash_in_hand": 600.0,
        "total_payout_earned": 40.0,
        "total_remitted": 0.0,
        "is_locked": True,
    }

    async def fake_find_one_and_update(flt, update, return_document=None):
        if flt.get("status") == remit_doc["status"]:
            remit_doc.update(update["$set"])
            return dict(remit_doc)
        return None

    async def fake_partner_update(flt, update):
        partner_doc.update(update["$set"])

    remit_col = MagicMock()
    remit_col.find_one_and_update = AsyncMock(side_effect=fake_find_one_and_update)
    remit_col.find_one = AsyncMock(side_effect=lambda *a, **k: dict(remit_doc))

    partner_col = MagicMock()
    partner_col.find_one = AsyncMock(return_value=partner_doc)
    partner_col.update_one = AsyncMock(side_effect=fake_partner_update)

    cols = {"rider_remittances": remit_col, "delivery_partners": partner_col}
    mock_db = MagicMock()
    mock_db.__getitem__.side_effect = lambda name: cols.get(name, MagicMock())

    with patch("app.routers.admin.database", mock_db), \
         patch("app.routers.admin.log_admin_action", AsyncMock()):
        # First approval succeeds and decrements CIH once (600 -> 300, net_due 260, unlocked)
        r1 = client.post(f"/admin/remittances/{remit_id}/approve", headers=admin_hdr)
        assert r1.status_code == 200, r1.text
        assert r1.json()["status"] == "APPROVED"
        assert r1.json()["net_cash_due"] == 260.0
        assert r1.json()["is_locked"] is False
        assert partner_doc["cash_in_hand"] == 300.0
        partner_col.update_one.assert_awaited_once()

        # Second approval attempt fails atomically with 409 Conflict (no double decrement)
        r2 = client.post(f"/admin/remittances/{remit_id}/approve", headers=admin_hdr)
        assert r2.status_code == 409
        assert partner_doc["cash_in_hand"] == 300.0
        partner_col.update_one.assert_awaited_once()

    # Reject flow leaves CIH untouched
    remit_doc_2 = {
        "_id": ObjectId(),
        "phone": "9998887776",
        "amount": 100.0,
        "utr_number": "999988887777",
        "status": "PENDING_VERIFICATION",
    }

    async def fake_reject_update(flt, update, return_document=None):
        if flt.get("status") == remit_doc_2["status"]:
            remit_doc_2.update(update["$set"])
            return dict(remit_doc_2)
        return None

    remit_col.find_one_and_update = AsyncMock(side_effect=fake_reject_update)
    partner_col.update_one.reset_mock()

    with patch("app.routers.admin.database", mock_db), \
         patch("app.routers.admin.log_admin_action", AsyncMock()):
        rr = client.post(
            f"/admin/remittances/{remit_doc_2['_id']}/reject",
            json={"reason": "Invalid UTR"},
            headers=admin_hdr,
        )
        assert rr.status_code == 200, rr.text
        assert rr.json()["status"] == "REJECTED"
        partner_col.update_one.assert_not_awaited()
