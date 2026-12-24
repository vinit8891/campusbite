"""Focused security regression tests for Phase 1 lockdown (P0)."""

from __future__ import annotations

import io
import os
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from bson import ObjectId
from fastapi.testclient import TestClient

from app.auth.roles import ADMIN, CUSTOMER, DELIVERY_PARTNER, RESTAURANT_OWNER
from app.auth.security import create_access_token
from app.core.env import EnvironmentValidationError, validate_environment
from app.main import app
from app.payments.config import is_razorpay_mock_mode


@pytest.fixture
def client():
    return TestClient(app)


def _auth(role: str, **claims):
    payload = {"sub": claims.pop("sub", f"{role}-id"), "role": role, **claims}
    return {"Authorization": f"Bearer {create_access_token(payload)}"}


def test_menu_update_idor_blocked(client):
    """PUT /menu/{item_id} checks DB owner email, ignoring spoofed request body."""
    attacker_headers = _auth(RESTAURANT_OWNER, email="attacker@campus.edu")
    existing_item = {"_id": "item-1", "restaurant_email": "victim@campus.edu", "name": "Dosa"}

    with patch("app.routes.menu.get_single_menu_item", new=AsyncMock(return_value=existing_item)), \
         patch("app.routes.menu.update_menu_item", new=AsyncMock()) as mock_update:
        resp = client.put(
            "/menu/item-1",
            headers=attacker_headers,
            json={
                "name": "Hacked Dosa",
                "description": "Tampered",
                "price": 1.0,
                "category": "Snacks",
                "image": "https://example.com/dosa.jpg",
                "restaurant_email": "attacker@campus.edu",
            },
        )
        assert resp.status_code == 403
        mock_update.assert_not_awaited()


def test_delivery_location_ownership_guards(client):
    """Unassigned runner cannot update and non-owner customer cannot read GPS."""
    order = {
        "_id": str(ObjectId()),
        "customer_id": "real-cust",
        "customer_email": "real@campus.edu",
        "phone": "9876543210",
        "restaurant_email": "canteen@campus.edu",
        "delivery_partner": {"phone": "9999999999"},
    }
    wrong_runner = _auth(DELIVERY_PARTNER, phone="9111111111")
    wrong_customer = _auth(CUSTOMER, sub="other-cust", email="other@campus.edu", phone="9222222222")

    with patch("app.routes.delivery.get_order_by_id", new=AsyncMock(return_value=order)):
        w_resp = client.post(
            f"/delivery/orders/{order['_id']}/location",
            headers=wrong_runner,
            json={"latitude": 18.4485, "longitude": 73.8260},
        )
        assert w_resp.status_code == 403

        r_resp = client.get(
            f"/delivery/orders/{order['_id']}/location",
            headers=wrong_customer,
        )
        assert r_resp.status_code == 403


def test_courier_active_orders_propagates_403_on_other_phone(client):
    """GET /courier/orders/active must propagate 403 instead of swallowing identity error."""
    runner = _auth(DELIVERY_PARTNER, phone="9876543210")
    resp = client.get("/courier/orders/active?phone=9111111111", headers=runner)
    assert resp.status_code == 403


def test_delivery_complete_requires_otp(client):
    """POST /delivery/orders/{id}/complete must reject missing OTP."""
    order_id = str(ObjectId())
    order = {
        "_id": order_id,
        "status": "Out for Delivery",
        "delivery_partner": {"phone": "9876543210"},
        "delivery_otp": 4321,
        "otp_verified": False,
    }
    runner = _auth(DELIVERY_PARTNER, phone="9876543210")

    with patch("app.routers.delivery._find_runner_document", new=AsyncMock(return_value={"phone": "9876543210", "agreement_signed": True})), \
         patch("app.routes.order.get_order_by_id", new=AsyncMock(return_value=order)):
        resp = client.post(
            f"/delivery/orders/{order_id}/complete",
            headers=runner,
            json={},
        )
        assert resp.status_code == 400
        assert "otp" in resp.json()["detail"].lower()


def test_delivery_partner_cannot_bypass_otp_via_status_endpoint(client):
    """PUT /orders/{id}/Delivered must reject DELIVERY_PARTNER direct status jump."""
    order_id = str(ObjectId())
    order = {
        "_id": order_id,
        "status": "Out for Delivery",
        "delivery_partner": {"phone": "9876543210"},
    }
    runner = _auth(DELIVERY_PARTNER, phone="9876543210")

    with patch("app.routes.order.get_order_by_id", new=AsyncMock(return_value=order)):
        resp = client.put(f"/orders/{order_id}/Delivered", headers=runner)
        assert resp.status_code == 400
        assert "otp" in resp.json()["detail"].lower()


def test_kyc_upload_validation_and_private_download(client, tmp_path):
    """KYC upload enforces MIME/magic-bytes/size; static /uploads is removed; download requires auth."""
    # Reject spoofed PNG magic bytes
    bad_resp = client.post(
        "/api/upload/kyc-document",
        files={"file": ("evil.png", io.BytesIO(b"not-a-png"), "image/png")},
    )
    assert bad_resp.status_code == 400

    # Reject unsupported MIME type
    bad_mime = client.post(
        "/api/upload/kyc-document",
        files={"file": ("doc.svg", io.BytesIO(b"<svg/>"), "image/svg+xml")},
    )
    assert bad_mime.status_code == 400

    # Reject oversized file (>5 MB)
    oversized = b"%PDF-1.4\n" + (b"0" * (5 * 1024 * 1024 + 10))
    big_resp = client.post(
        "/api/upload/kyc-document",
        files={"file": ("big.pdf", io.BytesIO(oversized), "application/pdf")},
    )
    assert big_resp.status_code == 413

    # Accept valid PDF and store under authenticated download path
    valid_pdf = b"%PDF-1.4\n%%EOF"
    with patch("app.routes.partner_onboarding.UPLOAD_DIR", str(tmp_path)):
        ok_resp = client.post(
            "/api/upload/kyc-document",
            files={"file": ("id_card.pdf", io.BytesIO(valid_pdf), "application/pdf")},
        )
        assert ok_resp.status_code == 200
        data = ok_resp.json()
        assert data["file_url"].startswith("/api/uploads/kyc/")
        assert data["file_url"].endswith(".pdf")

        # Unauthenticated download rejected
        assert client.get(data["file_url"]).status_code == 401

        # Static /uploads mount must no longer exist
        assert client.get(f"/uploads/kyc/{data['filename']}").status_code == 404

        # Admin download succeeds
        admin_headers = _auth(ADMIN, email="admin@campus.edu")
        dl_resp = client.get(data["file_url"], headers=admin_headers)
        assert dl_resp.status_code == 200
        assert dl_resp.content.startswith(b"%PDF-")


def test_production_env_guards_reject_unsafe_config():
    """validate_environment fails fast in production on mock/test Razorpay, weak secret, or missing webhook secret."""
    base_prod = {
        "ENVIRONMENT": "production",
        "MONGODB_URL": "mongodb://localhost:27017",
        "DATABASE_NAME": "campusbite_prod",
        "SECRET_KEY": "a" * 40,
        "RAZORPAY_MOCK": "0",
        "RAZORPAY_KEY_ID": "rzp_live_123456",
        "RAZORPAY_KEY_SECRET": "live_secret_value_123",
        "RAZORPAY_WEBHOOK_SECRET": "webhook_secret_value_123",
    }

    with patch("app.core.env.load_dotenv"):
        # Valid production env passes
        with patch.dict(os.environ, base_prod, clear=True):
            validate_environment()
            assert is_razorpay_mock_mode() is False

        # Mock enabled fails in prod
        with patch.dict(os.environ, {**base_prod, "RAZORPAY_MOCK": "1"}, clear=True):
            assert is_razorpay_mock_mode() is False
            with pytest.raises(EnvironmentValidationError):
                validate_environment()

        # Test key fails in prod
        with patch.dict(os.environ, {**base_prod, "RAZORPAY_KEY_ID": "rzp_test_12345"}, clear=True):
            with pytest.raises(EnvironmentValidationError):
                validate_environment()

        # Missing webhook secret fails in prod
        with patch.dict(os.environ, {**base_prod, "RAZORPAY_WEBHOOK_SECRET": ""}, clear=True):
            with pytest.raises(EnvironmentValidationError):
                validate_environment()

        # Weak secret fails in prod
        with patch.dict(os.environ, {**base_prod, "SECRET_KEY": "short"}, clear=True):
            with pytest.raises(EnvironmentValidationError):
                validate_environment()
