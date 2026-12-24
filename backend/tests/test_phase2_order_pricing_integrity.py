"""Phase 2 regression tests: OTP persistence & privacy, server-authoritative pricing, and runner remittances."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch
from bson import ObjectId
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.auth.security import create_access_token
from app.auth.roles import ADMIN, CUSTOMER, DELIVERY_PARTNER, RESTAURANT_OWNER


@pytest.fixture
def client():
    return TestClient(app)


def _auth_headers(role: str, **extra):
    token = create_access_token({
        "sub": extra.pop("sub", f"{role.lower()}_test_1"),
        "role": role,
        **extra,
    })
    return {"Authorization": f"Bearer {token}"}


def test_otp_persists_across_polls_and_hidden_from_runner_and_restaurant(client):
    """OTP generated on GET /orders/{id} is persisted once and omitted for DELIVERY_PARTNER & RESTAURANT_OWNER."""
    oid = str(ObjectId())
    order_store = {
        "_id": ObjectId(oid),
        "id": oid,
        "customer_phone": "9876543210",
        "phone": "9876543210",
        "restaurant_email": "canteen@campus.in",
        "delivery_partner_phone": "9998887776",
        "status": "Out for Delivery",
        "delivery_otp": None,
        "fulfillment_mode": "delivery",
        "delivery_type": "HOSTEL_BATCH",
        "items": [{"id": "i1", "name": "Pasta", "base_price": 50.0, "price": 61.0, "unit_price": 61.0, "quantity": 1}],
        "items_subtotal": 61.0,
        "gst": 3.05,
        "delivery_fee": 15.0,
        "platform_fee": 3.0,
        "total_amount": 82.0,
        "total": 82.0,
        "round_off": -0.05,
        "payment_method": "cod",
        "created_at": datetime.now(UTC),
    }

    async def fake_update_one(query, update):
        if "$set" in update and "delivery_otp" in update["$set"]:
            order_store["delivery_otp"] = update["$set"]["delivery_otp"]

    mock_orders_col = MagicMock()
    mock_orders_col.update_one = AsyncMock(side_effect=fake_update_one)

    mock_rest_col = MagicMock()
    mock_rest_col.find_one = AsyncMock(return_value=None)

    def get_col(name):
        if name == "orders":
            return mock_orders_col
        return mock_rest_col

    mock_db = MagicMock()
    mock_db.__getitem__.side_effect = get_col

    customer_hdr = _auth_headers(CUSTOMER, phone="9876543210", email="s@campus.in")
    admin_hdr = _auth_headers(ADMIN, email="admin@campus.in")
    runner_hdr = _auth_headers(DELIVERY_PARTNER, phone="9998887776", email="r@campus.in")
    owner_hdr = _auth_headers(RESTAURANT_OWNER, email="canteen@campus.in")

    with patch("app.routes.order.get_order_by_id", AsyncMock(return_value=order_store)), \
         patch("app.routes.order.database", mock_db):
        # Poll 1 by customer generates and persists OTP
        r1 = client.get(f"/orders/{oid}", headers=customer_hdr)
        assert r1.status_code == 200, r1.text
        otp1 = r1.json().get("delivery_otp")
        assert otp1 and len(str(otp1)) == 4 and str(otp1).isdigit()
        assert order_store["delivery_otp"] == otp1
        mock_orders_col.update_one.assert_awaited_once()

        # Poll 2 by customer returns same persisted OTP without regenerating
        r2 = client.get(f"/orders/{oid}", headers=customer_hdr)
        assert r2.status_code == 200
        assert r2.json().get("delivery_otp") == otp1
        mock_orders_col.update_one.assert_awaited_once()

        # Admin sees OTP
        ra = client.get(f"/orders/{oid}", headers=admin_hdr)
        assert ra.status_code == 200
        assert ra.json().get("delivery_otp") == otp1

        # Delivery runner must NOT see delivery_otp
        rr = client.get(f"/orders/{oid}", headers=runner_hdr)
        assert rr.status_code == 200
        assert rr.json().get("delivery_otp") is None

        # Restaurant owner must NOT see delivery_otp
        ro = client.get(f"/orders/{oid}", headers=owner_hdr)
        assert ro.status_code == 200
        assert ro.json().get("delivery_otp") is None


def test_post_orders_rejects_tampered_client_item_price_and_preserves_get_fields(client):
    """POST /orders uses MongoDB menu price (rejects tampered total) and GET /orders/{id} preserves tip/discount/round_off/takeaway fees."""
    customer_hdr = _auth_headers(CUSTOMER, phone="9876543210", email="s@campus.in")

    tampered_payload = {
        "restaurant_email": "canteen@campus.in",
        "customer_name": "Student",
        "phone": "9876543210",
        "address": "Hostel A",
        "fulfillment_mode": "delivery",
        "payment_method": "cod",
        "items": [{"id": "pasta_1", "name": "Pasta", "price": 1.0, "quantity": 1}],
        "total_amount": 20.0,
    }

    with patch("app.routes.order.database") as mock_db, \
         patch("app.routes.order.create_order", AsyncMock()), \
         patch("app.routes.order.schedule_notification", MagicMock()):
        mock_db["menu"].find_one = AsyncMock(return_value={
            "_id": "pasta_1", "name": "Pasta", "price": 50.0, "available": True
        })
        resp = client.post("/orders", json=tampered_payload, headers=customer_hdr)
        assert resp.status_code == 400
        assert "Order amount mismatch" in resp.json()["detail"]

    # GET preserves tip_amount, discount_amount, round_off, takeaway fees & stored total
    oid = str(ObjectId())
    takeaway_order = {
        "_id": ObjectId(oid),
        "id": oid,
        "customer_phone": "9876543210",
        "phone": "9876543210",
        "restaurant_email": "canteen@campus.in",
        "status": "Placed",
        "fulfillment_mode": "takeaway",
        "delivery_type": "COUNTER_TAKEAWAY",
        "items": [{"id": "i1", "name": "Pasta", "base_price": 50.0, "price": 61.0, "unit_price": 61.0, "quantity": 1}],
        "items_subtotal": 61.0,
        "gst": 3.05,
        "delivery_fee": 0.0,
        "platform_fee": 2.0,
        "tip_amount": 10.0,
        "discount_amount": 15.0,
        "round_off": -0.05,
        "total_amount": 61.0,
        "total": 61.0,
        "payment_method": "cod",
        "created_at": datetime.now(UTC),
    }

    with patch("app.routes.order.get_order_by_id", AsyncMock(return_value=takeaway_order)), \
         patch("app.routes.order.database") as mock_db:
        mock_db.__getitem__.return_value.find_one = AsyncMock(return_value=None)
        r = client.get(f"/orders/{oid}", headers=customer_hdr)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["delivery_fee"] == 0.0
        assert body["platform_fee"] == 2.0
        assert body["tip_amount"] == 10.0
        assert body["discount_amount"] == 15.0
        assert body["round_off"] == -0.05
        assert body["total_amount"] == 61.0


def test_post_orders_without_coupon_does_not_hit_clean_code_error(client):
    """POST /orders without coupon_code completes cleanly without UnboundLocalError on clean_code."""
    customer_hdr = _auth_headers(CUSTOMER, phone="9876543210", email="s@campus.in")
    payload = {
        "restaurant_email": "canteen@campus.in",
        "customer_name": "Student",
        "phone": "9876543210",
        "address": "Hostel A",
        "fulfillment_mode": "delivery",
        "payment_method": "online",
        "items": [{"id": "pasta_1", "name": "Pasta", "price": 50.0, "quantity": 1}],
        "total_amount": 82.05,
    }
    oid = str(ObjectId())
    with patch("app.routes.order.database") as mock_db, \
         patch("app.routes.order.create_order", AsyncMock(return_value=oid)) as mock_create, \
         patch("app.routes.order.schedule_notification", MagicMock()):
        mock_db["menu"].find_one = AsyncMock(return_value={
            "_id": "pasta_1", "name": "Pasta", "price": 50.0, "available": True
        })
        resp = client.post("/orders", json=payload, headers=customer_hdr)
        assert resp.status_code == 200, resp.text
        created = mock_create.call_args[0][0]
        assert created["coupon_code"] is None
        assert created["discount_amount"] == 0.0
        assert created["items"][0]["base_price"] == 50.0
        assert created["items"][0]["unit_price"] == 61.0


def test_post_orders_rejects_unavailable_menu_item(client):
    """POST /orders rejects unavailable menu items with HTTP 400."""
    customer_hdr = _auth_headers(CUSTOMER, phone="9876543210", email="s@campus.in")
    payload = {
        "restaurant_email": "canteen@campus.in",
        "customer_name": "Student",
        "phone": "9876543210",
        "address": "Hostel A",
        "fulfillment_mode": "delivery",
        "payment_method": "cod",
        "items": [{"id": "pasta_1", "name": "Pasta", "price": 50.0, "quantity": 1}],
        "total_amount": 82.0,
    }
    with patch("app.routes.order.database") as mock_db:
        mock_db["menu"].find_one = AsyncMock(return_value={
            "_id": "pasta_1", "name": "Pasta", "price": 50.0, "available": False
        })
        resp = client.post("/orders", json=payload, headers=customer_hdr)
        assert resp.status_code == 400
        assert "unavailable" in resp.json()["detail"].lower()


def test_courier_remittances_requires_auth_utr_and_never_clears_cih(client):
    """POST /courier/remittances requires DELIVERY_PARTNER auth + UTR (>=6 chars) and creates PENDING_VERIFICATION."""
    # Unauthenticated -> 401
    assert client.post("/courier/remittances", json={"amount": 250.0, "utr_number": "1234567890"}).status_code == 401

    runner_hdr = _auth_headers(DELIVERY_PARTNER, phone="9998887776", email="r@campus.in")

    # Missing / short UTR -> 400
    r_short = client.post("/courier/remittances", json={"amount": 250.0, "utr_number": "123"}, headers=runner_hdr)
    assert r_short.status_code == 400

    # Zero/negative amount -> 400
    r_zero = client.post("/courier/remittances", json={"amount": 0, "utr_number": "432198765432"}, headers=runner_hdr)
    assert r_zero.status_code == 400

    # Valid submission -> inserts PENDING_VERIFICATION into rider_remittances and never touches CIH
    inserted = []
    mock_remit_col = MagicMock()

    async def fake_insert(doc):
        inserted.append(doc)
        res = MagicMock()
        res.inserted_id = ObjectId()
        return res

    mock_remit_col.insert_one = AsyncMock(side_effect=fake_insert)
    mock_users_col = MagicMock()
    mock_users_col.update_one = AsyncMock()

    mock_db = MagicMock()
    mock_db.__getitem__.side_effect = lambda name: mock_remit_col if name == "rider_remittances" else mock_users_col

    from app.db.database import get_database
    app.dependency_overrides[get_database] = lambda: mock_db
    try:
        with patch("app.routes.courier.database", mock_db):
            r_ok = client.post(
                "/courier/remittances",
                json={"amount": 325.5, "utr_number": "432198765432"},
                headers=runner_hdr,
            )
            assert r_ok.status_code == 200, r_ok.text
            data = r_ok.json()
            assert data["status"] == "PENDING_VERIFICATION"
            assert data["utr_number"] == "432198765432"
            assert data["amount"] == 325.5
            assert len(inserted) == 1
            assert inserted[0]["status"] == "PENDING_VERIFICATION"
            mock_users_col.update_one.assert_not_awaited()
    finally:
        app.dependency_overrides.pop(get_database, None)
