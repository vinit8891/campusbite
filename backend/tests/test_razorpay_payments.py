"""Tests for Razorpay payment initiation and verification router."""

from __future__ import annotations

import hashlib
import hmac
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
        "sub": "cust-123",
        "email": "test@campus.edu",
        "phone": "9876543210",
        "role": CUSTOMER,
    })
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def other_customer_headers():
    token = create_access_token({
        "sub": "cust-999",
        "email": "other@campus.edu",
        "phone": "9111111111",
        "role": CUSTOMER,
    })
    return {"Authorization": f"Bearer {token}"}


def test_create_order_unauthenticated(client):
    """Returns 401 when unauthenticated caller tries to create payment order."""
    response = client.post(
        "/payments/create-order",
        json={"order_id": str(ObjectId()), "amount": 250.0},
    )
    assert response.status_code == 401


def test_create_order_forbidden_non_owner(client, other_customer_headers):
    """Returns 403 when authenticated customer does not own the order."""
    order_id = ObjectId()
    mock_order = {
        "_id": order_id,
        "total_amount": 250.0,
        "customer_email": "test@campus.edu",
    }
    with patch("app.routes.payments.database") as mock_db:
        mock_orders = AsyncMock()
        mock_orders.find_one.return_value = mock_order
        mock_db.__getitem__.return_value = mock_orders
        mock_db.orders = mock_orders
        response = client.post(
            "/payments/create-order",
            json={"order_id": str(order_id)},
            headers=other_customer_headers,
        )
        assert response.status_code == 403


def test_create_order_nonexistent(client, customer_headers):
    """Returns 404 when order cannot be found in MongoDB."""
    with patch("app.routes.payments.database") as mock_db:
        mock_orders = AsyncMock()
        mock_orders.find_one.return_value = None
        mock_db.__getitem__.return_value = mock_orders
        mock_db.orders = mock_orders

        response = client.post(
            "/payments/create-order",
            json={"order_id": str(ObjectId()), "amount": 250.0},
            headers=customer_headers,
        )
        assert response.status_code == 404
        assert response.json()["detail"] == "Order not found"


def test_create_order_success(client, customer_headers):
    """Creates Razorpay order and returns expected payload in paise."""
    order_id = ObjectId()
    mock_order = {
        "_id": order_id,
        "total_amount": 250.0,
        "customer_email": "test@campus.edu",
    }

    with patch("app.routes.payments.database") as mock_db, \
         patch("app.routes.payments._get_razorpay_client") as mock_client_factory:
        mock_orders = AsyncMock()
        mock_orders.find_one.return_value = mock_order
        mock_orders.update_one.return_value = MagicMock(modified_count=1)
        mock_db.__getitem__.return_value = mock_orders
        mock_db.orders = mock_orders

        mock_rzp_client = MagicMock()
        mock_rzp_client.order.create.return_value = {
            "id": "order_rzp_test_12345",
            "amount": 25000,
            "currency": "INR",
            "receipt": str(order_id),
            "status": "created",
        }
        mock_client_factory.return_value = (mock_rzp_client, "rzp_test_key_123", "secret_123")

        response = client.post(
            "/payments/create-order",
            json={"order_id": str(order_id), "amount": 250.0},
            headers=customer_headers,
        )
        assert response.status_code == 200
        data = response.json()
        assert data["razorpay_order_id"] == "order_rzp_test_12345"
        assert data["amount"] == 25000
        assert data["currency"] == "INR"
        assert data["key_id"] == "rzp_test_key_123"

        # Assert database was updated with razorpay_order_id
        mock_orders.update_one.assert_called_once()
        args, kwargs = mock_orders.update_one.call_args
        assert args[1]["$set"]["razorpay_order_id"] == "order_rzp_test_12345"


def test_verify_payment_invalid_signature(client, customer_headers):
    """Rejects invalid Razorpay signature and 'mock' bypass strings with 400."""
    order_id = ObjectId()
    mock_order = {
        "_id": order_id,
        "total_amount": 250.0,
        "customer_email": "test@campus.edu",
        "razorpay_order_id": "order_123",
    }
    with patch("app.routes.payments.database") as mock_db, \
         patch("app.routes.payments._get_razorpay_client") as mock_client_factory:
        mock_orders = AsyncMock()
        mock_orders.find_one.return_value = mock_order
        mock_db.__getitem__.return_value = mock_orders
        mock_db.orders = mock_orders

        mock_rzp_client = MagicMock()
        import razorpay.errors
        mock_rzp_client.utility.verify_payment_signature.side_effect = (
            razorpay.errors.SignatureVerificationError("Signature Verification Failed")
        )
        mock_client_factory.return_value = (mock_rzp_client, "rzp_test_key_123", "secret_123")

        response = client.post(
            "/payments/verify",
            json={
                "razorpay_order_id": "order_123",
                "razorpay_payment_id": "pay_123",
                "razorpay_signature": "mock_bypass_sig",
                "order_id": str(order_id),
            },
            headers=customer_headers,
        )
        assert response.status_code == 400
        assert response.json()["detail"] == "Invalid payment signature"


def test_verify_payment_success(client, customer_headers):
    """Verifies valid signature, updates order to paid_online, generates 4-digit OTP."""
    order_id = ObjectId()
    mock_order = {
        "_id": order_id,
        "total_amount": 250.0,
        "customer_email": "test@campus.edu",
    }

    secret = "secret_123"
    payload_str = "order_123|pay_123"
    valid_sig = hmac.new(secret.encode(), payload_str.encode(), hashlib.sha256).hexdigest()

    with patch("app.routes.payments.database") as mock_db, \
         patch("app.routes.payments._get_razorpay_client") as mock_client_factory:
        mock_orders = AsyncMock()
        mock_orders.find_one.return_value = mock_order
        mock_orders.update_one.return_value = MagicMock(modified_count=1)
        mock_db.__getitem__.return_value = mock_orders
        mock_db.orders = mock_orders

        mock_rzp_client = MagicMock()
        mock_rzp_client.utility.verify_payment_signature.return_value = True
        mock_client_factory.return_value = (mock_rzp_client, "rzp_test_key_123", secret)

        response = client.post(
            "/payments/verify",
            json={
                "razorpay_order_id": "order_123",
                "razorpay_payment_id": "pay_123",
                "razorpay_signature": valid_sig,
                "order_id": str(order_id),
            },
            headers=customer_headers,
        )
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert data["status"] == "paid_online"

        mock_orders.update_one.assert_called_once()
        args, kwargs = mock_orders.update_one.call_args
        set_fields = args[1]["$set"]
        assert set_fields["payment_status"] == "paid_online"
        assert set_fields["status"] == "placed"
        assert set_fields["razorpay_payment_id"] == "pay_123"
        assert set_fields["razorpay_signature"] == valid_sig
        assert 1000 <= set_fields["delivery_otp"] <= 9999


def test_require_razorpay_credentials_live_and_test_keys():
    """Validates that both rzp_live_ and rzp_test_ keys are permitted."""
    import os
    from app.payments.config import (
        PaymentConfigError,
        is_razorpay_mock_mode,
        public_razorpay_config,
        require_razorpay_credentials,
    )

    # Test Live Key
    with patch.dict(os.environ, {"RAZORPAY_KEY_ID": "rzp_live_abc12345", "RAZORPAY_KEY_SECRET": "secret_live", "RAZORPAY_MOCK": "0"}):
        assert is_razorpay_mock_mode() is False
        key_id, secret = require_razorpay_credentials()
        assert key_id == "rzp_live_abc12345"
        assert secret == "secret_live"
        cfg = public_razorpay_config()
        assert cfg["mode"] == "live"
        assert cfg["enabled"] is True

    # Test Test Key
    with patch.dict(os.environ, {"RAZORPAY_KEY_ID": "rzp_test_xyz98765", "RAZORPAY_KEY_SECRET": "secret_test", "RAZORPAY_MOCK": "0"}):
        assert is_razorpay_mock_mode() is False
        key_id, secret = require_razorpay_credentials()
        assert key_id == "rzp_test_xyz98765"
        assert secret == "secret_test"
        cfg = public_razorpay_config()
        assert cfg["mode"] == "test"
        assert cfg["enabled"] is True

    # Test Invalid Key Format
    with patch.dict(os.environ, {"RAZORPAY_KEY_ID": "rzp_invalid_123", "RAZORPAY_KEY_SECRET": "secret_123", "RAZORPAY_MOCK": "0"}):
        with pytest.raises(PaymentConfigError) as exc_info:
            require_razorpay_credentials()
        assert "Invalid Razorpay key format. Key must start with rzp_live_ or rzp_test_." in str(exc_info.value)


@pytest.mark.parametrize("falsy_val", ["0", "false", "False", "no", "off"])
def test_is_razorpay_mock_mode_falsy(falsy_val):
    """Ensures mock mode is properly disabled for all falsy string representations."""
    import os
    from app.payments.config import is_razorpay_mock_mode

    with patch.dict(os.environ, {"RAZORPAY_MOCK": falsy_val, "RAZORPAY_KEY_ID": "rzp_test_mock_123"}):
        assert is_razorpay_mock_mode() is False


@pytest.mark.parametrize("truthy_val", ["1", "true", "True", "yes", "on"])
def test_is_razorpay_mock_mode_truthy(truthy_val):
    """Ensures mock mode is properly enabled for all truthy string representations."""
    import os
    from app.payments.config import is_razorpay_mock_mode

    with patch.dict(os.environ, {"RAZORPAY_MOCK": truthy_val, "RAZORPAY_KEY_ID": "rzp_test_real_123"}):
        assert is_razorpay_mock_mode() is True

