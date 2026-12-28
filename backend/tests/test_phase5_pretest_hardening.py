"""Phase 5 pre-test hardening & canonicalization verification tests (mocked, no live DB)."""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
from unittest.mock import AsyncMock, MagicMock, patch

from bson import ObjectId
import pytest
from fastapi.testclient import TestClient

from app.auth.roles import CUSTOMER, DELIVERY_PARTNER
from app.auth.security import create_access_token
from app.core.env import validate_environment
from app.main import app


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def customer_headers():
    token = create_access_token({
        "sub": "cust-p5",
        "email": "p5@campus.edu",
        "phone": "9876500000",
        "role": CUSTOMER,
    })
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def courier_headers():
    token = create_access_token({
        "sub": "rider-p5",
        "email": "rider@campus.edu",
        "phone": "9876511111",
        "role": DELIVERY_PARTNER,
    })
    return {"Authorization": f"Bearer {token}"}


def test_prod_env_emits_non_fatal_operational_warnings(caplog):
    """Production validation passes with live keys + strong secret, warning on unset/beta operational vars."""
    strong_secret = "a" * 48
    env = {
        "ENVIRONMENT": "production",
        "MONGODB_URL": "mongodb+srv://prod.example.com",
        "DATABASE_NAME": "campusbite_prod",
        "SECRET_KEY": strong_secret,
        "RAZORPAY_MOCK": "0",
        "RAZORPAY_KEY_ID": "rzp_live_1234567890",
        "RAZORPAY_KEY_SECRET": "live_secret_value_placeholder",
        "RAZORPAY_WEBHOOK_SECRET": "webhook_secret_placeholder",
        "FRONTEND_URL": "https://campusbite-beta.vercel.app",
        "ALLOWED_ORIGINS": "http://localhost:3000",
        "RESEND_API_KEY": "",
        "SMTP_PASSWORD": "",
        "SENTRY_DSN": "",
    }
    with patch("app.core.env.load_dotenv"), patch.dict(os.environ, env, clear=True):
        with caplog.at_level(logging.WARNING, logger="app.core.env"):
            validate_environment()

    warning_text = "\n".join(rec.getMessage() for rec in caplog.records if rec.levelno == logging.WARNING)
    assert "FRONTEND_URL" in warning_text
    assert "ALLOWED_ORIGINS" in warning_text
    assert "RESEND_API_KEY" in warning_text
    assert "SENTRY_DSN" in warning_text
    assert strong_secret not in warning_text
    assert "live_secret_value_placeholder" not in warning_text


def test_create_order_rejects_tampered_client_amount(client, customer_headers):
    """Canonical /payments/create-order rejects tampered client amount with 400."""
    order_id = ObjectId()
    mock_order = {
        "_id": order_id,
        "total_amount": 250.0,
        "customer_email": "p5@campus.edu",
    }
    with patch("app.routes.payments.database") as mock_db:
        mock_orders = AsyncMock()
        mock_orders.find_one.return_value = mock_order
        mock_db.__getitem__.return_value = mock_orders
        mock_db.orders = mock_orders

        res = client.post(
            "/payments/create-order",
            json={"order_id": str(order_id), "amount": 1.0},
            headers=customer_headers,
        )
        assert res.status_code == 400
        assert "mismatch" in res.json()["detail"].lower()


def test_verify_payment_idempotency_and_conflict(client, customer_headers):
    """Duplicate /payments/verify returns idempotent 200 for same payment_id, 409 for different payment_id."""
    order_id = ObjectId()
    paid_order = {
        "_id": order_id,
        "total_amount": 250.0,
        "customer_email": "p5@campus.edu",
        "payment_status": "paid_online",
        "razorpay_order_id": "order_rzp_idem",
        "razorpay_payment_id": "pay_rzp_orig",
    }
    secret = "secret_p5"
    sig = hmac.new(secret.encode(), b"order_rzp_idem|pay_rzp_orig", hashlib.sha256).hexdigest()

    with patch("app.routes.payments.database") as mock_db, \
         patch("app.routes.payments._get_razorpay_client") as mock_client_factory:
        mock_orders = AsyncMock()
        mock_orders.find_one.return_value = paid_order
        mock_db.__getitem__.return_value = mock_orders
        mock_db.orders = mock_orders
        mock_client_factory.return_value = (MagicMock(), "rzp_test_key", secret)

        # Same payment_id -> idempotent 200
        res_same = client.post(
            "/payments/verify",
            json={
                "razorpay_order_id": "order_rzp_idem",
                "razorpay_payment_id": "pay_rzp_orig",
                "razorpay_signature": sig,
                "order_id": str(order_id),
            },
            headers=customer_headers,
        )
        assert res_same.status_code == 200
        assert res_same.json()["idempotent"] is True

        # Different payment_id -> 409 Conflict
        res_diff = client.post(
            "/payments/verify",
            json={
                "razorpay_order_id": "order_rzp_idem",
                "razorpay_payment_id": "pay_rzp_other",
                "razorpay_signature": sig,
                "order_id": str(order_id),
            },
            headers=customer_headers,
        )
        assert res_diff.status_code == 409


@pytest.mark.parametrize(
    "completed_count,expected_tier,expected_bonus",
    [
        (2, None, 0.0),
        (3, "Tier 1", 20.0),
        (6, "Tier 2", 50.0),
        (10, "Tier 3", 100.0),
    ],
)
def test_courier_milestones_today_uses_canonical_tiers(
    client, courier_headers, completed_count, expected_tier, expected_bonus
):
    """GET /courier/milestones/today aligns with canonical MILESTONE_TIER_1/2/3 (3/6/10 -> 20/50/100)."""
    mock_orders = AsyncMock()
    mock_orders.count_documents.return_value = completed_count
    with patch("app.db.database.database", {"orders": mock_orders}):
        res = client.get("/courier/milestones/today", headers=courier_headers)
    assert res.status_code == 200
    body = res.json()
    assert body["completed_today"] == completed_count
    assert body["unlocked_tier"] == expected_tier
    assert body["bonus_earned"] == expected_bonus
