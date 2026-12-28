from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException

from app.auth.auth import assert_same_identity, require_roles
from app.auth.roles import ADMIN, DELIVERY_PARTNER
from app.core.logging import get_logger
from app.db.database import database

from app.payments.amounts import (
    MAX_UNREMITTED_CASH_LIMIT,
    RIDER_BASE_PAYOUT,
    RIDER_BATCH_ADDON_PAYOUT,
    calculate_rider_payout,
    calculate_batch_rider_earnings,
)

router = APIRouter(
    prefix="/delivery-dashboard",
    tags=["Delivery Dashboard"],
)

logger = get_logger(__name__)

orders = database["orders"]

DELIVERY_EARNING_PER_ORDER = 20.0
ASSIGNED_STATUSES = ["Assigned"]
PICKED_UP_STATUSES = ["Picked Up", "Out for Delivery"]


def _start_of_today_utc() -> datetime:
    now = datetime.now(UTC)
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


def _start_of_week_utc() -> datetime:
    today = _start_of_today_utc()
    return today - timedelta(days=today.weekday())


def _start_of_month_utc() -> datetime:
    today = _start_of_today_utc()
    return today.replace(day=1)


def _as_utc(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)
    return None


from app.models.order import normalize_order_financials


def _serialize_order(order: dict) -> dict:
    item = dict(order)
    item["_id"] = str(item["_id"])
    return normalize_order_financials(item)


@router.get("/stats/{phone}")
async def delivery_stats(
    phone: str,
    current_user: Annotated[
        dict, Depends(require_roles(DELIVERY_PARTNER, ADMIN))
    ],
):

    logger.info("delivery_dashboard.stats request received")
    if not phone:
        raise HTTPException(
            status_code=400,
            detail="Delivery partner phone is required",
        )

    assert_same_identity(current_user, phone=phone)

    # ==========================================
    # Partner's orders
    # ==========================================

    partner_orders = orders.find(
        {"delivery_partner.phone": phone}
    ).sort("delivery_partner.accepted_at", -1)

    pending = 0
    completed = 0
    earnings = 0.0
    earned_wages = 0.0
    rider_tips = 0.0
    total_cod_collected = 0.0

    assigned_orders = 0
    picked_up_orders = 0
    delivered_today = 0
    earnings_today = 0.0
    total_deliveries = 0
    deliveries_this_week = 0
    deliveries_this_month = 0
    recent_assigned_orders: list[dict] = []

    today_start = _start_of_today_utc()
    week_start = _start_of_week_utc()
    month_start = _start_of_month_utc()
    seen_batch_ids: set[str] = set()
    seen_drop_locations: set[str] = set()

    async for order in partner_orders:

        status = order.get("status")

        # Orders still being handled (legacy)
        if status in [
            "Assigned",
            "Accepted",
            "Picked Up",
            "Out for Delivery",
        ]:
            pending += 1

        # Completed deliveries
        if status == "Delivered":
            completed += 1
            total_deliveries += 1

            pricing_breakdown = order.get("pricing_breakdown") or {}
            tip_amount = float(
                pricing_breakdown.get("tip_amount")
                or order.get("tip_amount")
                or order.get("tip")
                or 0.0
            )
            rider_tips += round(tip_amount, 2)

            batch_id = str(order.get("batch_id") or "").strip()
            drop_loc = str(
                (order.get("delivery_location") or {}).get("building")
                or order.get("hostel_block")
                or order.get("delivery_address")
                or order.get("address")
                or ""
            ).lower().strip()

            is_batch_addon = bool(
                order.get("is_batch_addon")
                or order.get("isBatchAddon")
                or pricing_breakdown.get("is_batch_addon")
            )
            if batch_id and batch_id in seen_batch_ids:
                is_batch_addon = True
            elif drop_loc and drop_loc in seen_drop_locations:
                is_batch_addon = True
            elif order.get("is_primary_batch_order") is False:
                is_batch_addon = True

            if batch_id:
                seen_batch_ids.add(batch_id)
            if drop_loc:
                seen_drop_locations.add(drop_loc)

            subtotal = float(
                order.get("food_subtotal")
                or order.get("subtotal")
                or order.get("app_subtotal")
                or pricing_breakdown.get("food_subtotal")
                or 0.0
            )
            is_night_surge = bool(order.get("is_night_surge") or pricing_breakdown.get("is_night_surge"))

            if pricing_breakdown.get("delivery_partner_earning") is not None:
                earning = float(pricing_breakdown["delivery_partner_earning"])
            else:
                earning = calculate_rider_payout(
                    subtotal=subtotal,
                    is_batch_addon=is_batch_addon,
                    is_night_surge=is_night_surge,
                    tip=tip_amount,
                )

            earnings += round(earning, 2)
            earned_wages += round(earning - tip_amount, 2)

            pm = str(order.get("payment_method") or "").lower().strip()
            if "cod" in pm or "cash" in pm:
                total_cod_collected += float(order.get("total") or 0.0)

            delivered_at = _as_utc(order.get("delivered_at")) or _as_utc(
                order.get("created_at")
            )
            if delivered_at:
                if delivered_at >= today_start:
                    delivered_today += 1
                    earnings_today += round(earning, 2)
                if delivered_at >= week_start:
                    deliveries_this_week += 1
                if delivered_at >= month_start:
                    deliveries_this_month += 1

        if status in ASSIGNED_STATUSES:
            assigned_orders += 1
            if len(recent_assigned_orders) < 5:
                recent_assigned_orders.append(_serialize_order(order))

        if status in PICKED_UP_STATUSES:
            picked_up_orders += 1

    partner_doc = await database["delivery_partners"].find_one({"phone": phone})
    total_remitted = float(
        (partner_doc or {}).get("total_remitted")
        or (partner_doc or {}).get("approved_remittances")
        or (partner_doc or {}).get("remitted_amount")
        or 0.0
    )

    earnings = round(earnings, 2)
    earned_wages = round(earned_wages, 2)
    rider_tips = round(rider_tips, 2)
    total_cod_collected = round(total_cod_collected, 2)
    total_remitted = round(total_remitted, 2)

    # Net balance calculation: net_balance = total_cash_collected_cod - (earned_wages + rider_tips)
    net_balance = round((total_cod_collected - total_remitted) - (earned_wages + rider_tips), 2)

    if net_balance < 0:
        platform_payout_to_courier = round(abs(net_balance), 2)
        courier_dues_to_platform = 0.0
        payout_status = "Pending Disbursement"
    elif net_balance > 0:
        platform_payout_to_courier = 0.0
        courier_dues_to_platform = round(net_balance, 2)
        payout_status = "Remittance Due"
    else:
        platform_payout_to_courier = 0.0
        courier_dues_to_platform = 0.0
        payout_status = "Settled"

    net_cash_due = courier_dues_to_platform
    unremitted_cod_balance = max(0.0, round(total_cod_collected - total_remitted, 2))
    is_locked = courier_dues_to_platform >= MAX_UNREMITTED_CASH_LIMIT
    lockout_reason = (
        f"Cash-in-Hand limit of ₹{int(MAX_UNREMITTED_CASH_LIMIT)} exceeded. Remit pending cash via UPI to unlock order claiming."
        if is_locked
        else None
    )
    excess_amount = max(0.0, round(courier_dues_to_platform - MAX_UNREMITTED_CASH_LIMIT, 2))

    result = {
        # Legacy fields (unchanged)
        "phone": phone,
        "pending": pending,
        "completed": completed,
        "earnings": earnings,
        "rating": 4.9,
        "cash_in_hand": total_cod_collected,
        "total_payout_earned": earnings,
        "earned_wages": earned_wages,
        "rider_tips": rider_tips,
        "net_balance": net_balance,
        "courier_dues_to_platform": courier_dues_to_platform,
        "platform_payout_to_courier": platform_payout_to_courier,
        "payout_status": payout_status,
        "total_cash_collected_cod": total_cod_collected,
        "net_cash_due": net_cash_due,
        "unremitted_cod_balance": unremitted_cod_balance,
        "is_locked": is_locked,
        "isLocked": is_locked,
        "lockout_reason": lockout_reason,
        "excess_amount": excess_amount,
        "max_limit": MAX_UNREMITTED_CASH_LIMIT,
        "cash_reconciliation": {
            "total_cod_collected": total_cod_collected,
            "total_cash_collected_cod": total_cod_collected,
            "total_payout_earned": earnings,
            "earned_wages": earned_wages,
            "rider_tips": rider_tips,
            "net_balance": net_balance,
            "courier_dues_to_platform": courier_dues_to_platform,
            "platform_payout_to_courier": platform_payout_to_courier,
            "payout_status": payout_status,
            "net_cash_due": net_cash_due,
            "completed_deliveries": completed,
            "isLocked": is_locked,
            "is_locked": is_locked,
            "lockout_reason": lockout_reason,
            "excess_amount": excess_amount,
            "max_limit": MAX_UNREMITTED_CASH_LIMIT,
        },
        # Extended read-only dashboard fields
        "is_verified": bool((partner_doc or {}).get("is_verified", False)),
        "verification_status": (partner_doc or {}).get("verification_status") or "pending",
        "is_active": bool((partner_doc or {}).get("is_active", False)),
        "is_on_duty": bool((partner_doc or {}).get("is_on_duty", False)),
        "assigned_orders": assigned_orders,
        "picked_up_orders": picked_up_orders,
        "delivered_today": delivered_today,
        "earnings_today": earnings_today,
        "total_deliveries": total_deliveries,
        "deliveries_this_week": deliveries_this_week,
        "deliveries_this_month": deliveries_this_month,
        "recent_assigned_orders": recent_assigned_orders,
    }
    logger.info("delivery_dashboard.stats completed successfully")
    return result


@router.get("/active-run")
@router.get("/my-runs")
async def get_active_run(
    current_user: Annotated[
        dict, Depends(require_roles(DELIVERY_PARTNER, ADMIN))
    ],
    phone: str | None = None,
):
    """
    Returns the active assigned run for the courier partner.
    Auto-heals ghost active orders: if order does not exist in MongoDB or is
    cancelled, delivered, or rejected, unsets the fields on the courier doc
    and returns { "active_run": null, "orders": [], "status": "idle" }.
    """
    from bson import ObjectId

    target_phone = phone or current_user.get("phone")
    courier_id = (
        current_user.get("_id")
        or current_user.get("id")
        or current_user.get("courier_id")
    )

    unset_fields = {
        "current_order_id": "",
        "active_run": "",
        "assigned_order_id": "",
        "active_order_id": "",
    }

    async def _auto_heal_courier_docs():
        c_ids = set()
        if courier_id:
            c_ids.add(str(courier_id))
        if courier_doc and courier_doc.get("_id"):
            c_ids.add(str(courier_doc["_id"]))

        for col_name in ["couriers", "delivery_partners", "users"]:
            try:
                col = database[col_name]
                for cid in c_ids:
                    if ObjectId.is_valid(cid):
                        c_filter = {
                            "$or": [
                                {"_id": ObjectId(cid)},
                                {"_id": cid},
                                {"id": cid},
                            ]
                        }
                    else:
                        c_filter = {
                            "$or": [
                                {"_id": cid},
                                {"id": cid},
                            ]
                        }
                    await col.update_many(c_filter, {"$unset": unset_fields})
                if target_phone:
                    await col.update_many({"phone": target_phone}, {"$unset": unset_fields})
            except Exception as exc:
                logger.warning(
                    "Failed to clear stale active run in col=%s courier_id=%s error=%s",
                    col_name,
                    cid,
                    exc,
                )

    # 1. Check courier document for current_order_id / active_order_id / active_run
    courier_doc = None
    for col_name in ["couriers", "delivery_partners", "users"]:
        try:
            col = database[col_name]
            if target_phone:
                courier_doc = await col.find_one({"phone": target_phone})
                if courier_doc:
                    break
            if not courier_doc and courier_id:
                if ObjectId.is_valid(str(courier_id)):
                    courier_doc = await col.find_one({"_id": ObjectId(str(courier_id))})
                if not courier_doc:
                    courier_doc = await col.find_one({"_id": str(courier_id)})
                if courier_doc:
                    break
        except Exception as exc:
            logger.warning(
                "Courier document lookup failed col=%s courier_id=%s error=%s",
                col_name,
                courier_id,
                exc,
            )

    order_ref = None
    if courier_doc:
        order_ref = (
            courier_doc.get("current_order_id")
            or courier_doc.get("active_order_id")
            or courier_doc.get("assigned_order_id")
            or courier_doc.get("active_run")
        )

    # 2. If courier document has an order reference, verify order in orders collection
    if order_ref:
        order_ref_id = (
            str(order_ref.get("_id") or order_ref.get("id") or "")
            if isinstance(order_ref, dict)
            else str(order_ref)
        )
        if order_ref_id:
            order_query: list[dict[str, Any]] = [
                {"_id": order_ref_id},
                {"id": order_ref_id},
            ]
            if ObjectId.is_valid(order_ref_id):
                order_query.append({"_id": ObjectId(order_ref_id)})

            existing_order = await orders.find_one({"$or": order_query})
            order_status = str((existing_order or {}).get("status", "")).strip().upper()

            # If order does not exist or status is CANCELLED, DELIVERED, REJECTED
            if not existing_order or order_status in ["CANCELLED", "DELIVERED", "REJECTED"]:
                await _auto_heal_courier_docs()
                return {"active_run": None, "orders": [], "status": "idle"}
            elif order_status in ["ASSIGNED", "PICKED UP", "PICKED_UP", "OUT FOR DELIVERY", "OUT_FOR_DELIVERY"]:
                serialized = _serialize_order(existing_order)
                return {
                    "active_run": serialized,
                    "orders": [serialized],
                    "status": serialized.get("status", "assigned"),
                    **serialized,
                }

    # 3. Query orders collection for active order assigned to this courier phone
    if not target_phone:
        await _auto_heal_courier_docs()
        return {"active_run": None, "orders": [], "status": "idle"}

    active_order = await orders.find_one({
        "$or": [
            {"delivery_partner.phone": target_phone},
            {"delivery_partner_phone": target_phone},
            {"courier_phone": target_phone},
        ],
        "status": {
            "$in": [
                "Assigned",
                "assigned",
                "Picked Up",
                "picked_up",
                "Out for Delivery",
                "out_for_delivery",
            ]
        },
    })

    if not active_order:
        await _auto_heal_courier_docs()
        return {"active_run": None, "orders": [], "status": "idle"}

    serialized = _serialize_order(active_order)
    return {
        "active_run": serialized,
        "orders": [serialized],
        "status": serialized.get("status", "assigned"),
        **serialized,
    }

