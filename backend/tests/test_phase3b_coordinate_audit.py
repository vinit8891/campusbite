"""Phase 3b mock tests: real per-restaurant coordinates vs missing pickup pin."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch
from bson import ObjectId
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.auth.roles import CUSTOMER
from app.auth.security import create_access_token


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def customer_headers():
    token = create_access_token({
        "sub": "cust_coord_1",
        "phone": "9876543210",
        "email": "student@zeal.edu",
        "role": CUSTOMER,
    })
    return {"Authorization": f"Bearer {token}"}


def test_get_order_returns_exact_custom_restaurant_coordinates(client, customer_headers):
    """GET /orders/{id} preserves distinct custom restaurant coordinates (18.4551, 73.8319)."""
    oid = str(ObjectId())
    rid = str(ObjectId())

    fake_order = {
        "_id": ObjectId(oid),
        "id": oid,
        "customer_phone": "9876543210",
        "phone": "9876543210",
        "restaurant_id": rid,
        "restaurant_email": "realpartner@example.com",
        "status": "Preparing",
        "total_amount": 82.0,
        "address": "Hostel Block A",
        "payment_method": "cod",
        "delivery_otp": "4321",
        "created_at": datetime.now(UTC),
    }
    fake_restaurant = {
        "_id": ObjectId(rid),
        "name": "Real Partner Kitchen",
        "address": "Katraj Main Road",
        "phone": "9000011111",
        "latitude": 18.4551,
        "longitude": 73.8319,
    }

    rest_col = MagicMock()
    rest_col.find_one = AsyncMock(return_value=fake_restaurant)
    mock_db = MagicMock()
    mock_db.__getitem__.return_value = rest_col

    with patch("app.routes.order.get_order_by_id", AsyncMock(return_value=fake_order)), \
         patch("app.routes.order.database", mock_db):
        resp = client.get(f"/orders/{oid}", headers=customer_headers)
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["restaurant_latitude"] == 18.4551
        assert body["restaurant_longitude"] == 73.8319
        assert body["restaurant"]["latitude"] == 18.4551
        assert body["restaurant"]["longitude"] == 73.8319
        assert body["restaurant_latitude"] != 18.4485
        assert body["restaurant_longitude"] != 73.8267


def test_get_order_returns_null_when_restaurant_has_no_saved_pin(client, customer_headers):
    """GET /orders/{id} never substitutes Narhe fallback when restaurant coordinates are missing."""
    oid = str(ObjectId())
    rid = str(ObjectId())

    fake_order = {
        "_id": ObjectId(oid),
        "id": oid,
        "customer_phone": "9876543210",
        "phone": "9876543210",
        "restaurant_id": rid,
        "restaurant_email": "nopin@example.com",
        "status": "Preparing",
        "total_amount": 82.0,
        "address": "Hostel Block A",
        "payment_method": "cod",
        "delivery_otp": "5678",
        "created_at": datetime.now(UTC),
    }
    fake_restaurant_no_pin = {
        "_id": ObjectId(rid),
        "name": "No-Pin Eatery",
        "address": "Campus South Wing",
        "phone": "9000022222",
        "latitude": None,
        "longitude": None,
    }

    rest_col = MagicMock()
    rest_col.find_one = AsyncMock(return_value=fake_restaurant_no_pin)
    mock_db = MagicMock()
    mock_db.__getitem__.return_value = rest_col

    with patch("app.routes.order.get_order_by_id", AsyncMock(return_value=fake_order)), \
         patch("app.routes.order.database", mock_db):
        resp = client.get(f"/orders/{oid}", headers=customer_headers)
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body.get("restaurant_latitude") is None
        assert body.get("restaurant_longitude") is None
        assert body["restaurant"]["latitude"] is None
        assert body["restaurant"]["longitude"] is None
