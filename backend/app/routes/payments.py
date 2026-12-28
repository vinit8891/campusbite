"""Razorpay payment initiation and verification router."""

from datetime import datetime, timezone
import os
import random
from typing import Annotated, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel
import razorpay

from app.auth.auth import require_roles
from app.auth.roles import CUSTOMER
from app.core.config import settings
from app.core.logging import get_logger
from app.core.rate_limiter import limiter
from app.db.database import database
from app.models.order import get_order_query
from app.payments.amounts import assert_client_total_matches, from_paise
from app.payments.config import PaymentConfigError, is_razorpay_mock_mode, require_razorpay_credentials
from app.payments.constants import PAYMENT_STATUS_PAID
from app.payments.razorpay_client import verify_payment_signature
from app.payments.service import (
    assert_customer_owns_order,
    trusted_order_amount_paise,
)
from app.services.notification_service import (
    notify_order_placed,
    schedule_notification,
)

logger = get_logger(__name__)

router = APIRouter(
    prefix="/payments",
    tags=["Payments"],
)


def _get_orders_collection():
    if hasattr(database, "orders"):
        return database.orders
    if isinstance(database, dict):
        return database.get("orders")
    return database["orders"]


def _get_razorpay_client():
    try:
        key_id, key_secret = require_razorpay_credentials()
    except PaymentConfigError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    client = razorpay.Client(auth=(key_id, key_secret))
    return client, key_id, key_secret


def _assert_customer_owns_order(order: dict, current_user: dict) -> None:
    """Delegate ownership verification to canonical payment service helper."""
    assert_customer_owns_order(order, current_user)


class CreateOrderPayload(BaseModel):
    order_id: str
    amount: Optional[float] = None


class VerifyPaymentPayload(BaseModel):
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str
    order_id: str


@router.post("/create-order")
@limiter.limit("10/minute")
async def create_order(
    request: Request,
    payload: CreateOrderPayload,
    current_user: Annotated[dict, Depends(require_roles(CUSTOMER))],
):
    """
    POST /payments/create-order
    Fetch order, verify customer ownership, calculate authoritative amount in paise,
    create Razorpay order, and persist razorpay_order_id onto MongoDB order document.
    """
    logger.info("payments.create_order received order_id=%s", payload.order_id)

    from app.models.system import get_system_settings
    sys_config = await get_system_settings(database)
    if not sys_config.get("is_platform_active", True):
        raise HTTPException(
            status_code=503,
            detail=sys_config.get("maintenance_message", "CampusBite is currently paused for scheduled maintenance."),
        )

    orders_col = _get_orders_collection()
    order = await orders_col.find_one(get_order_query(payload.order_id))

    if not order:
        raise HTTPException(status_code=404, detail="Order not found")

    _assert_customer_owns_order(order, current_user)

    amount_in_paise = trusted_order_amount_paise(order)
    if amount_in_paise <= 0:
        raise HTTPException(status_code=400, detail="Invalid order amount")

    assert_client_total_matches(payload.amount, from_paise(amount_in_paise))

    client, key_id, _ = _get_razorpay_client()

    try:
        if is_razorpay_mock_mode():
            razorpay_order = {
                "id": f"order_mock_{str(order['_id'])[:14]}",
                "amount": amount_in_paise,
                "currency": "INR",
                "receipt": str(order["_id"]),
                "status": "created",
            }
        else:
            razorpay_order = client.order.create({
                "amount": amount_in_paise,
                "currency": "INR",
                "receipt": str(order["_id"]),
                "notes": {
                    "campus_order_id": str(order["_id"]),
                    "customer_email": order.get("customer_email", ""),
                },
            })
    except Exception as exc:
        logger.error("Razorpay order creation failed: %s", exc)
        raise HTTPException(
            status_code=502,
            detail="Razorpay order creation failed",
        ) from exc

    razorpay_order_id = razorpay_order["id"]

    await orders_col.update_one(
        {"_id": order["_id"]},
        {"$set": {"razorpay_order_id": razorpay_order_id}},
    )

    return {
        "razorpay_order_id": razorpay_order_id,
        "amount": amount_in_paise,
        "currency": "INR",
        "key_id": key_id,
    }


@router.post("/verify")
async def verify_payment(
    payload: VerifyPaymentPayload,
    background_tasks: BackgroundTasks,
    current_user: Annotated[dict, Depends(require_roles(CUSTOMER))],
):
    """
    POST /payments/verify
    Verify order ownership and HMAC-SHA256 signature using client.utility.verify_payment_signature.
    Update order document with payment status, timestamp, and 4-digit delivery handover OTP.
    """
    logger.info("payments.verify received order_id=%s", payload.order_id)

    orders_col = _get_orders_collection()
    order = await orders_col.find_one(get_order_query(payload.order_id))

    if not order:
        raise HTTPException(status_code=404, detail="Order not found")

    _assert_customer_owns_order(order, current_user)

    if order.get("payment_status") in ("paid_online", PAYMENT_STATUS_PAID):
        if (
            order.get("razorpay_payment_id")
            and order.get("razorpay_payment_id") != payload.razorpay_payment_id
        ):
            raise HTTPException(
                status_code=409,
                detail="Order already paid with a different payment id.",
            )
        return {
            "success": True,
            "status": order.get("payment_status"),
            "idempotent": True,
        }

    stored_rzp_order_id = order.get("razorpay_order_id")
    if stored_rzp_order_id and stored_rzp_order_id != payload.razorpay_order_id:
        raise HTTPException(status_code=400, detail="Razorpay order ID mismatch")

    _, _, key_secret = _get_razorpay_client()

    try:
        is_valid = verify_payment_signature(
            payload.razorpay_order_id,
            payload.razorpay_payment_id,
            payload.razorpay_signature,
            key_secret=key_secret,
        )
    except PaymentConfigError as exc:
        logger.warning("payments.verify config error order_id=%s error=%s", payload.order_id, exc)
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        logger.warning("payments.verify signature check failed order_id=%s error=%s", payload.order_id, exc)
        is_valid = False

    if not is_valid:
        logger.warning("payments.verify invalid signature order_id=%s", payload.order_id)
        raise HTTPException(status_code=400, detail="Invalid payment signature")

    delivery_otp = order.get("delivery_otp")
    if not delivery_otp or not str(delivery_otp).isdigit() or len(str(delivery_otp)) != 4:
        delivery_otp = random.randint(1000, 9999)

    update_fields = {
        "payment_status": "paid_online",
        "status": "placed",
        "razorpay_payment_id": payload.razorpay_payment_id,
        "razorpay_signature": payload.razorpay_signature,
        "paid_at": datetime.now(timezone.utc),
        "delivery_otp": int(delivery_otp),
        "otp_verified": False,
        "failed_otp_attempts": 0,
    }

    await orders_col.update_one(
        {"_id": order["_id"]},
        {"$set": update_fields},
    )

    try:
        schedule_notification(
            background_tasks,
            notify_order_placed,
            str(order["_id"]),
        )
    except Exception as exc:
        logger.warning("payments.verify notification scheduling failed order_id=%s error=%s", payload.order_id, exc)

    try:
        from app.services.batch_scheduler import find_or_create_batch_for_order
        await find_or_create_batch_for_order(order)
    except Exception as exc:
        logger.warning("payments.verify batch scheduling failed order_id=%s error=%s", payload.order_id, exc)

    return {
        "success": True,
        "status": "paid_online",
    }
