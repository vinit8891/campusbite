from typing import Annotated, Any, Callable
import re
from datetime import datetime, timezone
from bson import ObjectId

from fastapi import APIRouter, Body, Depends, HTTPException, Query

from app.auth.auth import require_roles, get_current_admin_user
from app.auth.roles import ADMIN, RESTAURANT_OWNER
from app.core.logging import get_logger
from app.core.sanitize import sanitize_search_query
from app.db.database import get_database, database
from app.models.system import get_system_settings, update_system_settings


router = APIRouter(
    prefix="/admin",
    tags=["Admin"],
)
alias_router = APIRouter(
    tags=["Admin"],
)

logger = get_logger(__name__)


def _stringify_id(doc: dict) -> str:
    return str(doc.get("_id", ""))


def _iso_date(value):
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def _get_col(db_obj: Any, col_name: str) -> Any:
    if db_obj is None:
        return None
    if isinstance(db_obj, dict):
        return db_obj.get(col_name)
    if hasattr(db_obj, col_name):
        return getattr(db_obj, col_name)
    try:
        return db_obj[col_name]
    except Exception:
        return None



def _safe_customer(doc: dict) -> dict:
    return {
        "id": _stringify_id(doc),
        "name": doc.get("full_name") or doc.get("name") or "",
        "email": doc.get("email") or "",
        "phone": doc.get("phone") or "",
        "created_at": _iso_date(doc.get("created_at")),
    }


def _safe_restaurant_owner(doc: dict) -> dict:
    return {
        "id": _stringify_id(doc),
        "name": doc.get("owner_name") or doc.get("name") or "",
        "email": doc.get("email") or "",
        "restaurant": doc.get("restaurant_name") or "",
    }


def _safe_delivery_partner(doc: dict) -> dict:
    online = doc.get("online")
    if online is True:
        status = "Online"
    elif online is False:
        status = "Offline"
    else:
        status = "Unknown"

    return {
        "id": _stringify_id(doc),
        "name": doc.get("name") or "",
        "email": doc.get("email") or "",
        "status": status,
    }


def _text_search_filter(fields: list[str], q: str | None) -> dict:
    if not q or not q.strip():
        return {}

    escaped = re.escape(q.strip())
    return {
        "$or": [
            {field: {"$regex": escaped, "$options": "i"}}
            for field in fields
        ]
    }


async def _list_safe(
    collection_name: str,
    fields: list[str],
    serializer: Callable[[dict], dict],
    q: str | None,
    *,
    page: int = 1,
    limit: int = 20,
) -> dict:
    from app.core.pagination import (
        normalize_limit,
        normalize_page,
        paginated_response,
        skip_for,
    )

    query = _text_search_filter(fields, sanitize_search_query(q))
    safe_page = normalize_page(page)
    safe_limit = normalize_limit(limit, default=20)
    total = await database[collection_name].count_documents(query)
    pages = max(1, (total + safe_limit - 1) // safe_limit) if total else 1
    meta_page = min(safe_page, pages)

    results: list[dict] = []
    cursor = (
        database[collection_name]
        .find(query)
        .sort("_id", -1)
        .skip(skip_for(meta_page, safe_limit))
        .limit(safe_limit)
    )

    async for doc in cursor:
        results.append(serializer(doc))

    return paginated_response(
        results, total=total, page=meta_page, limit=safe_limit
    )

@router.get("/health")
async def admin_health(
    current_user: Annotated[dict, Depends(require_roles(ADMIN))],
):
    """Simple protected admin probe used for auth verification."""
    logger.info("admin.health request received")
    result = {
        "ok": True,
        "role": current_user.get("role"),
        "email": current_user.get("email"),
    }
    logger.info("admin.health completed successfully")
    return result


from app.models.analytics import get_admin_financial_analytics


@router.get("/analytics")
@router.get("/analytics/financial-summary")
async def admin_analytics(
    current_user: Annotated[dict, Depends(require_roles(ADMIN))],
):
    """Aggregated financial metrics from delivered orders for admin dashboard."""
    logger.info("admin.analytics request received")
    metrics = await get_admin_financial_analytics()
    logger.info("admin.analytics completed successfully")
    return metrics


@router.get("/stats")
async def admin_stats(
    current_user: Annotated[dict, Depends(require_roles(ADMIN))],
):
    """Platform-wide document counts and financial summary for the admin dashboard."""
    logger.info("admin.stats request received")
    financials = await get_admin_financial_analytics()
    result = {
        "users": await database["users"].count_documents({}),
        "restaurant_owners": await database["restaurant_owners"].count_documents(
            {}
        ),
        "restaurants": await database["restaurants"].count_documents({}),
        "delivery_partners": await database["delivery_partners"].count_documents(
            {}
        ),
        "orders": await database["orders"].count_documents({}),
        **financials,
    }
    logger.info("admin.stats completed successfully")
    return result


@router.get("/users/customers")
async def list_customers(
    _: Annotated[dict, Depends(require_roles(ADMIN))],
    q: Annotated[str | None, Query()] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    """Safe read-only customer list for admin (no secrets)."""
    return await _list_safe(
        "users",
        ["full_name", "name", "email", "phone"],
        _safe_customer,
        q,
        page=page,
        limit=limit,
    )


@router.get("/users/restaurant-owners")
async def list_restaurant_owners(
    _: Annotated[dict, Depends(require_roles(ADMIN))],
    q: Annotated[str | None, Query()] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    """Safe read-only restaurant-owner list for admin (no secrets)."""
    return await _list_safe(
        "restaurant_owners",
        ["owner_name", "name", "email", "restaurant_name", "phone"],
        _safe_restaurant_owner,
        q,
        page=page,
        limit=limit,
    )


@router.get("/users/delivery-partners")
async def list_delivery_partners(
    _: Annotated[dict, Depends(require_roles(ADMIN))],
    q: Annotated[str | None, Query()] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    """Safe read-only delivery-partner list for admin (no secrets)."""
    return await _list_safe(
        "delivery_partners",
        ["name", "email", "phone", "vehicle", "vehicle_number"],
        _safe_delivery_partner,
        q,
        page=page,
        limit=limit,
    )


@router.get("/subscription-plans")
async def list_subscription_plans(
    _: Annotated[dict, Depends(require_roles(ADMIN))],
    q: Annotated[str | None, Query()] = None,
    restaurant_email: Annotated[str | None, Query()] = None,
    active: Annotated[bool | None, Query()] = None,
):
    from app.core.sanitize import sanitize_email
    from app.models.subscription_plan import list_plans_admin

    items = await list_plans_admin(
        q=sanitize_search_query(q),
        restaurant_email=sanitize_email(restaurant_email),
        active=active,
    )
    return {"items": items}


from bson import ObjectId
from bson.errors import InvalidId
from fastapi import HTTPException, status
from app.core.audit import log_admin_action

ACTIVE_ORDER_STATUSES = [
    "Pending",
    "Accepted",
    "Preparing",
    "Ready for Pickup",
    "Assigned",
    "Picked Up",
    "Out for Delivery",
]


def _to_object_id(id_str: str):
    try:
        return ObjectId(id_str)
    except (InvalidId, TypeError, ValueError):
        return None


def _id_filter(user_id: str) -> dict:
    oid = _to_object_id(user_id)
    if oid:
        return {"$or": [{"_id": oid}, {"_id": user_id}]}
    return {"_id": user_id}


@router.delete("/users/{role}/{user_id}")
@router.delete("/users/{user_id}")
async def delete_user(
    user_id: str,
    current_user: Annotated[dict, Depends(require_roles(ADMIN))],
    role: str | None = None,
):
    """
    Deletes a customer, restaurant owner, or delivery partner.
    Guarded with admin authorization, prevents self-deletion, and verifies active order constraints.
    """
    admin_email = (
        current_user.get("email") or current_user.get("sub") or ""
    ).strip().lower()

    # 1. Determine target collection
    role_normalized = (role or "").strip().lower().replace("-", "_").replace(" ", "_")
    target_collection_name = None
    if role_normalized in ["customers", "customer", "user", "users"]:
        target_collection_name = "users"
    elif role_normalized in [
        "restaurant_owners",
        "restaurant_owner",
        "owner",
        "owners",
        "restaurant",
    ]:
        target_collection_name = "restaurant_owners"
    elif role_normalized in [
        "delivery_partners",
        "delivery_partner",
        "driver",
        "drivers",
    ]:
        target_collection_name = "delivery_partners"

    query = _id_filter(user_id)
    user_doc = None
    collection_name = None

    if target_collection_name:
        user_doc = await database[target_collection_name].find_one(query)
        if user_doc:
            collection_name = target_collection_name
    else:
        # Search collections in order
        for col_name in ["users", "restaurant_owners", "delivery_partners"]:
            found = await database[col_name].find_one(query)
            if found:
                user_doc = found
                collection_name = col_name
                break

    if not user_doc or not collection_name:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )

    # 2. Prevent self-deletion
    user_email = (user_doc.get("email") or "").strip().lower()
    user_doc_id = str(user_doc.get("_id", ""))
    if (
        user_email == admin_email
        or user_id == str(current_user.get("id"))
        or user_doc_id == str(current_user.get("id"))
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot delete the currently logged-in admin account.",
        )

    # 3. Active dependency checks
    if collection_name == "restaurant_owners":
        if user_email:
            active_order = await database["orders"].find_one(
                {
                    "restaurant_email": user_email,
                    "status": {"$in": ACTIVE_ORDER_STATUSES},
                }
            )
            if active_order:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Cannot delete restaurant owner with active unfulfilled orders.",
                )
            # Clean up associated restaurant and menu documents
            await database["restaurants"].delete_many({"email": user_email})
            await database["menu"].delete_many({"restaurant_email": user_email})

    elif collection_name == "delivery_partners":
        partner_phone = user_doc.get("phone")
        filter_clause = []
        if partner_phone:
            filter_clause.append({"delivery_partner_phone": partner_phone})
        if user_email:
            filter_clause.append({"delivery_partner_email": user_email})

        if filter_clause:
            active_delivery = await database["orders"].find_one(
                {
                    "$or": filter_clause,
                    "status": {
                        "$in": ["Assigned", "Picked Up", "Out for Delivery"]
                    },
                }
            )
            if active_delivery:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Cannot delete delivery partner with active delivery assignments.",
                )

    elif collection_name == "users":
        customer_phone = user_doc.get("phone")
        filter_clause = []
        if customer_phone:
            filter_clause.append({"phone": customer_phone})
        if user_email:
            filter_clause.append({"customer_email": user_email})

        if filter_clause:
            active_order = await database["orders"].find_one(
                {
                    "$or": filter_clause,
                    "status": {"$in": ACTIVE_ORDER_STATUSES},
                }
            )
            if active_order:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Cannot delete customer with active unfulfilled orders.",
                )

    # 4. Perform deletion
    await database[collection_name].delete_one({"_id": user_doc["_id"]})

    # 5. Audit log
    await log_admin_action(
        admin_email=admin_email,
        action="delete_user",
        resource=collection_name,
        resource_id=user_id,
        metadata={"deleted_email": user_email, "role": collection_name},
    )

    return {"success": True, "message": "User deleted successfully"}


@router.delete("/orders/{order_id}")
async def delete_order(
    order_id: str,
    current_user: Annotated[dict, Depends(require_roles(ADMIN))],
):
    """
    Deletes an order record by ID.
    Guarded with admin authorization and logs audit action.
    """
    admin_email = (
        current_user.get("email") or current_user.get("sub") or ""
    ).strip().lower()

    query = _id_filter(order_id)
    order_doc = await database["orders"].find_one(query)
    if not order_doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Order not found",
        )

    await database["orders"].delete_one({"_id": order_doc["_id"]})

    # Automatically unassign any courier tied to the deleted order across collections
    order_id_str = str(order_doc["_id"])
    raw_order_id = str(order_doc.get("id") or order_id_str)
    candidate_ids = list({order_id, order_id_str, raw_order_id})
    unset_fields = {
        "current_order_id": "",
        "active_run": "",
        "assigned_order_id": "",
        "active_order_id": "",
    }
    courier_filter = {
        "$or": [
            {"current_order_id": {"$in": candidate_ids}},
            {"assigned_order_id": {"$in": candidate_ids}},
            {"active_order_id": {"$in": candidate_ids}},
            {"active_run._id": {"$in": candidate_ids}},
            {"active_run.id": {"$in": candidate_ids}},
        ]
    }
    for col_name in ["couriers", "delivery_partners", "users"]:
        try:
            await database[col_name].update_many(courier_filter, {"$unset": unset_fields})
        except Exception as exc:
            logger.warning("Failed unassigning couriers from %s on order delete: %s", col_name, exc)

    courier_phone = (
        (order_doc.get("delivery_partner") or {}).get("phone")
        or order_doc.get("delivery_partner_phone")
        or order_doc.get("courier_phone")
    )
    if courier_phone:
        for col_name in ["couriers", "delivery_partners", "users"]:
            try:
                await database[col_name].update_many({"phone": courier_phone}, {"$unset": unset_fields})
            except Exception as exc:
                logger.warning(
                    "Failed unassigning courier by phone from %s on order delete order_id=%s error=%s",
                    col_name,
                    order_id,
                    exc,
                )

    await log_admin_action(
        admin_email=admin_email,
        action="delete_order",
        resource="orders",
        resource_id=order_id,
        metadata={
            "customer_name": order_doc.get("customer_name") or "",
            "customer_email": order_doc.get("customer_email") or "",
            "restaurant_email": order_doc.get("restaurant_email") or "",
            "total": order_doc.get("total") or 0,
        },
    )

    return {"success": True, "message": "Order deleted successfully"}


@router.delete("/subscriptions/{subscription_id}")
async def delete_subscription(
    subscription_id: str,
    current_user: Annotated[dict, Depends(require_roles(ADMIN))],
):
    """
    Deletes a mess meal subscription record by ID and cleans up pending payments.
    Guarded with admin authorization and logs audit action.
    """
    admin_email = (
        current_user.get("email") or current_user.get("sub") or ""
    ).strip().lower()

    query = _id_filter(subscription_id)
    sub_doc = await database["subscriptions"].find_one(query)
    if not sub_doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Subscription not found",
        )

    await database["subscriptions"].delete_one({"_id": sub_doc["_id"]})

    # Clean up associated subscription payments
    sub_id_str = str(sub_doc["_id"])
    await database["subscription_payments"].delete_many(
        {"subscription_id": {"$in": [sub_id_str, subscription_id]}}
    )

    await log_admin_action(
        admin_email=admin_email,
        action="delete_subscription",
        resource="subscriptions",
        resource_id=subscription_id,
        metadata={
            "customer_email": sub_doc.get("customer_email") or "",
            "restaurant_email": sub_doc.get("restaurant_email") or "",
            "plan_type": f"{sub_doc.get('meal_type')} · {sub_doc.get('subscription_type')}",
        },
    )

    return {"success": True, "message": "Subscription deleted successfully"}


@router.put("/riders/remit/{phone}")
async def acknowledge_rider_remittance(
    phone: str,
    current_user: Annotated[dict, Depends(require_roles(ADMIN))],
    payload: dict | None = None,
):
    """
    Admin acknowledges / marks courier cash-in-hand remittance received.
    Resets courier cash-in-hand to 0 or deducts remitted amount, clears dues, and logs audit action.
    """
    admin_email = (
        current_user.get("email") or current_user.get("sub") or ""
    ).strip().lower()

    partner_doc = await database["delivery_partners"].find_one({"phone": phone})
    amount_remitted = float(payload.get("amount") or 0.0) if payload else 0.0

    if partner_doc:
        current_cih = float(partner_doc.get("cash_in_hand") or 0.0)
        remitted = amount_remitted if amount_remitted > 0 else current_cih
        new_cih = max(0.0, current_cih - remitted)
        total_payout = float(partner_doc.get("total_payout_earned") or 0.0)
        new_due = max(0.0, new_cih - total_payout)

        await database["delivery_partners"].update_one(
            {"_id": partner_doc["_id"]},
            {"$set": {"cash_in_hand": new_cih, "net_cash_due": new_due}},
        )

    await log_admin_action(
        admin_email=admin_email,
        action="acknowledge_rider_remittance",
        resource="delivery_partners",
        resource_id=phone,
        metadata={"phone": phone, "amount_remitted": amount_remitted},
    )

    return {
        "success": True,
        "message": f"Remittance acknowledged for courier {phone}",
        "phone": phone,
    }

def parse_date_range(date_str: str | None):
    """
    Normalizes incoming date parameter (YYYY-MM-DD, DD-MM-YYYY, ISO)
    into start-of-day, end-of-day datetimes and canonical YYYY-MM-DD prefix.
    """
    from datetime import datetime as dt, time as dt_time
    if not date_str:
        target_date = dt.now().date()
    else:
        date_clean = str(date_str).strip()
        try:
            if "-" in date_clean and len(date_clean.split("-")[0]) == 4:
                target_date = dt.strptime(date_clean, "%Y-%m-%d").date()
            elif "-" in date_clean:
                target_date = dt.strptime(date_clean, "%d-%m-%Y").date()
            else:
                target_date = dt.fromisoformat(date_clean).date()
        except Exception:
            target_date = dt.now().date()

    start_dt = dt.combine(target_date, dt_time.min)
    end_dt = dt.combine(target_date, dt_time.max)
    return start_dt, end_dt, target_date.strftime("%Y-%m-%d")


@router.get("/settlements/canteens")
async def get_canteen_settlements_breakdown(
    _: Annotated[dict, Depends(require_roles(ADMIN))],
    date: Annotated[str | None, Query()] = None,
):
    """
    Aggregates canteen daily settlements per restaurant for the specified date.
    Computes:
      - gross_food_sales = sum(order.items_subtotal)
      - platform_commission = sum(order.items_subtotal * 0.18)
      - gst_collected = sum(order.gst)
      - net_payout = gross_food_sales - platform_commission + gst_collected
    """
    start_dt, end_dt, date_prefix = parse_date_range(date)
    iso_prefix = f"^{date_prefix}"

    # Query delivered/completed orders matching date range
    orders = await database["orders"].find({
        "status": {"$in": ["delivered", "completed", "Delivered", "Completed"]},
        "$or": [
            {"created_at": {"$gte": start_dt, "$lte": end_dt}},
            {"created_at": {"$regex": iso_prefix}},
            {"delivered_at": {"$gte": start_dt, "$lte": end_dt}},
            {"delivered_at": {"$regex": iso_prefix}},
            {"order_date": {"$regex": iso_prefix}},
        ],
    }).to_list(1000)

    # Fetch all registered restaurants
    restaurants = await database["restaurants"].find({}).to_list(1000)

    # Fetch recorded settlement history for this date
    settled_cursor = database["canteen_settlements"].find({"settlement_date": date_prefix})
    settled_records = await settled_cursor.to_list(1000)
    settled_map = {}
    for sr in settled_records:
        r_id = str(sr.get("restaurant_id") or "")
        r_email = str(sr.get("restaurant_email") or "").strip().lower()
        if r_id:
            settled_map[r_id] = sr
        if r_email:
            settled_map[r_email] = sr

    def _get_subtotal(order: dict) -> float:
        if "items_subtotal" in order and order["items_subtotal"] is not None:
            return float(order["items_subtotal"])
        if "food_subtotal" in order and order["food_subtotal"] is not None:
            return float(order["food_subtotal"])
        items = order.get("items")
        if isinstance(items, list) and len(items) > 0:
            return sum(
                float(it.get("price", 0)) * int(it.get("quantity", 1))
                for it in items
            )
        return float(order.get("total_amount") or order.get("total") or 0.0)

    def _get_gst(order: dict, subtotal: float) -> float:
        if "gst" in order and order["gst"] is not None:
            return float(order["gst"])
        if "restaurant_gst" in order and order["restaurant_gst"] is not None:
            return float(order["restaurant_gst"])
        return round(subtotal * 0.05, 2)

    canteen_results = []
    total_sales = 0.0
    total_commission = 0.0
    total_gst = 0.0
    total_net = 0.0
    pending_net = 0.0
    paid_net = 0.0

    for rest in restaurants:
        r_id = str(rest.get("_id", ""))
        r_email = str(rest.get("email") or "").strip().lower()
        r_name = str(rest.get("name") or "").strip()

        # Match orders to this restaurant
        matching = []
        for o in orders:
            ord_rid = str(o.get("restaurant_id") or "")
            ord_email = str(o.get("restaurant_email") or "").strip().lower()
            ord_name = str(o.get("restaurant_name") or "").strip().lower()
            if (
                (r_id and ord_rid == r_id)
                or (r_email and ord_email == r_email)
                or (r_name and ord_name == r_name.lower())
            ):
                matching.append(o)

        gross = round(sum(_get_subtotal(o) for o in matching), 2)
        comm = round(gross * 0.18, 2)
        gst = round(sum(_get_gst(o, _get_subtotal(o)) for o in matching), 2)
        net = round(gross - comm + gst, 2)

        settled = settled_map.get(r_id) or settled_map.get(r_email)
        status = "Paid" if settled else "Pending"

        total_sales += gross
        total_commission += comm
        total_gst += gst
        total_net += net
        if status == "Paid":
            paid_net += net
        else:
            pending_net += net

        clean_slug = re.sub(r"[^a-z0-9]", "", r_name.lower()) or "canteen"
        upi = (
            rest.get("settlement_upi_id")
            or rest.get("upi_id")
            or f"{clean_slug}@okaxis"
        )

        canteen_results.append({
            "id": r_id,
            "restaurant_id": r_id,
            "restaurant_name": r_name,
            "restaurant_email": r_email,
            "phone": rest.get("phone") or "",
            "upi_id": upi,
            "bank_details": rest.get("bank_details") or {},
            "orders_count": len(matching),
            "gross_food_sales": gross,
            "platform_commission": comm,
            "gst_collected": gst,
            "net_payout": net,
            "status": status,
            "settled_at": settled.get("settled_at") if settled else None,
            "transaction_ref": settled.get("transaction_ref") if settled else None,
            "settlement_date": date_prefix,
            # Standard non-null financial attributes
            "items_subtotal": float(gross),
            "gst": float(gst),
            "delivery_fee": 0.0,
            "platform_fee": 0.0,
            "commission_amount": float(comm),
            "total_amount": float(round(gross + gst, 2)),
        })

    return {
        "canteens": canteen_results,
        "settlements": canteen_results,
        "summary": {
            "total_food_sales": round(total_sales, 2),
            "total_commission": round(total_commission, 2),
            "total_gst": round(total_gst, 2),
            "total_net_payout": round(total_net, 2),
            "pending_payout": round(pending_net, 2),
            "paid_payout": round(paid_net, 2),
        },
        "date": date_prefix,
    }


@router.post("/settlements/canteens/{canteen_id}/mark-paid")
async def mark_canteen_settlement_paid(
    canteen_id: str,
    current_user: Annotated[dict, Depends(require_roles(ADMIN))],
    payload: dict | None = None,
):
    """
    Marks a canteen daily settlement as Paid, recording UTR/transaction ref and audit trail.
    """
    from datetime import datetime as dt, timezone as dt_tz
    admin_email = (
        current_user.get("email") or current_user.get("sub") or "admin@campusbite.in"
    ).strip().lower()

    payload = payload or {}
    _, _, date_prefix = parse_date_range(payload.get("date") or payload.get("settlement_date"))

    query = _id_filter(canteen_id)
    rest_doc = await database["restaurants"].find_one(query)
    if not rest_doc:
        rest_doc = await database["restaurants"].find_one({"email": canteen_id})

    restaurant_name = (
        (rest_doc.get("name") if rest_doc else None)
        or payload.get("restaurant_name")
        or "Partner Restaurant"
    )
    restaurant_email = (
        (rest_doc.get("email") if rest_doc else None)
        or payload.get("restaurant_email")
        or canteen_id
    )
    amount = float(payload.get("amount") or payload.get("net_payout") or 0.0)
    upi_id = payload.get("upi_id") or (rest_doc.get("settlement_upi_id") if rest_doc else "") or ""
    txn_ref = payload.get("transaction_ref") or payload.get("utr") or f"UPI/{dt.now().strftime('%Y%m%d%H%M%S')}"

    from bson import ObjectId
    rest_id = str(rest_doc["_id"]) if rest_doc else canteen_id
    id_matches = [
        {"restaurant_id": rest_id},
        {"restaurant_name": restaurant_name},
        {"restaurant_email": restaurant_email},
    ]
    if ObjectId.is_valid(rest_id):
        id_matches.append({"restaurant_id": ObjectId(rest_id)})

    target_date_str = date_prefix
    gross_val = float(payload.get("gross_food_sales") or payload.get("gross_sales") or 0.0)
    if gross_val <= 0.0 and amount > 0:
        gross_val = round(amount / 0.87, 2)
    comm_val = float(payload.get("platform_commission") or payload.get("commission") or round(gross_val * 0.18, 2))
    gst_val = float(payload.get("gst") or payload.get("gst_amount") or round(gross_val * 0.05, 2))
    utr_no = txn_ref or "UPI/CAMPUS/2026"

    settlement_record = {
        "restaurant_id": rest_id,
        "restaurant_email": restaurant_email,
        "restaurant_name": restaurant_name,
        "settlement_date": date_prefix,
        "date": date_prefix,
        "amount": amount,
        "net_payout": amount,
        "net_payable_subtotal": amount,
        "gross_food_sales": gross_val,
        "gross_sales": gross_val,
        "platform_commission": comm_val,
        "commission": comm_val,
        "gst": gst_val,
        "gst_amount": gst_val,
        "orders_count": int(payload.get("orders_count") or 0),
        "transaction_ref": utr_no,
        "utr_number": utr_no,
        "upi_id": upi_id,
        "settled_at": dt.now(dt_tz.utc),
        "settled_by": admin_email,
        "status": "paid",
        "is_settled": True,
    }

    # 1. Update shared settlements collection
    settlements_col = database.get("settlements") if hasattr(database, "get") else (database["settlements"] if "settlements" in database else None)
    if settlements_col is not None:
        await settlements_col.update_one(
            {
                "$and": [
                    {"$or": id_matches},
                    {"$or": [{"date": target_date_str}, {"settlement_date": target_date_str}]},
                ]
            },
            {
                "$set": {
                    **settlement_record,
                    "status": "paid",
                    "is_settled": True,
                    "utr_number": utr_no,
                    "settled_at": dt.now(dt_tz.utc),
                }
            },
            upsert=True,
        )

    # 2. Update canteen_settlements collection
    canteen_col = database.get("canteen_settlements") if hasattr(database, "get") else (database["canteen_settlements"] if "canteen_settlements" in database else None)
    if canteen_col is not None:
        await canteen_col.update_one(
            {
                "$and": [
                    {"$or": id_matches},
                    {"$or": [{"settlement_date": date_prefix}, {"date": date_prefix}]},
                ]
            },
            {"$set": settlement_record},
            upsert=True,
        )

    await log_admin_action(
        admin_email=admin_email,
        action="mark_canteen_settlement_paid",
        resource="canteen_settlements",
        resource_id=f"{restaurant_email}_{date_prefix}",
        metadata={**settlement_record, "settled_at": dt.now(dt_tz.utc).isoformat()},
    )

    return {
        "success": True,
        "message": f"Settlement of ₹{amount:.2f} marked as Paid for {restaurant_name}",
        "settlement": {**settlement_record, "settled_at": dt.now(dt_tz.utc).isoformat()},
    }


@router.post("/settlements/mark-paid")
async def mark_canteen_settlement_paid_alias(
    current_user: Annotated[dict, Depends(require_roles(ADMIN))],
    payload: dict | None = None,
):
    payload = payload or {}
    canteen_id = (
        payload.get("restaurant_id")
        or payload.get("canteen_id")
        or payload.get("restaurant_email")
        or payload.get("id")
        or "canteen"
    )
    return await mark_canteen_settlement_paid(
        canteen_id=canteen_id,
        current_user=current_user,
        payload=payload,
    )


@router.get("/settlements/couriers")
async def get_courier_settlements_breakdown(
    _: Annotated[dict, Depends(require_roles(ADMIN))],
    date: Annotated[str | None, Query()] = None,
):
    """
    Aggregates courier Cash-in-Hand (CIH) and wage economics per courier for the specified date.
    Computes:
      - cod_collected = sum(order.total_amount if order.payment_method == "cod")
      - wages_earned = len(completed_orders) * 20.0
      - net_cash_due_to_admin = max(0.0, cod_collected - wages_earned)
    """
    start_dt, end_dt, date_prefix = parse_date_range(date)
    iso_prefix = f"^{date_prefix}"

    # Query delivered orders matching date range
    orders = await database["orders"].find({
        "status": {"$in": ["delivered", "completed", "Delivered", "Completed"]},
        "$or": [
            {"created_at": {"$gte": start_dt, "$lte": end_dt}},
            {"created_at": {"$regex": iso_prefix}},
            {"delivered_at": {"$gte": start_dt, "$lte": end_dt}},
            {"delivered_at": {"$regex": iso_prefix}},
            {"order_date": {"$regex": iso_prefix}},
        ],
    }).to_list(1000)

    # Fetch registered delivery partners
    partners = await database["delivery_partners"].find({}).sort("name", 1).to_list(1000)

    courier_results = []
    total_cod = 0.0
    total_wages = 0.0
    total_due = 0.0
    locked_count = 0

    for partner in partners:
        p_id = str(partner.get("_id", ""))
        p_phone = str(partner.get("phone") or "").strip()
        p_name = partner.get("name") or partner.get("full_name") or "Courier"

        # Match orders to this courier (ObjectId, string id, or phone)
        matching = []
        for o in orders:
            dp = o.get("delivery_partner")
            dp_id = ""
            dp_phone = ""
            if isinstance(dp, dict):
                dp_id = str(dp.get("id") or dp.get("_id") or "")
                dp_phone = str(dp.get("phone") or "").strip()
            elif isinstance(dp, str):
                dp_id = dp

            ord_dpid = str(o.get("delivery_partner_id") or "")
            ord_phone = str(o.get("delivery_partner_phone") or "").strip()

            if (
                (p_id and (p_id == dp_id or p_id == ord_dpid))
                or (p_phone and (p_phone == dp_phone or p_phone == ord_phone))
            ):
                matching.append(o)

        orders_completed = len(matching)
        cod_collected = round(
            sum(
                float(o.get("total_amount") or o.get("total") or 0.0)
                for o in matching
                if str(o.get("payment_method") or "").lower() == "cod"
            ),
            2,
        )
        # Calculate base wages vs tips and bonuses accurately
        base_wages = round(
            sum(
                float(o.get("courier_earning", 20.0)) for o in matching
            ),
            2,
        )
        tips_earned = round(
            sum(
                float(
                    (o.get("pricing_breakdown") or {}).get("tip_amount")
                    or o.get("tip_amount")
                    or o.get("tip")
                    or 0.0
                )
                for o in matching
            ),
            2,
        )
        bonus_earned = round(
            sum(
                float(o.get("bonus") or o.get("bonus_amount") or 0.0)
                for o in matching
            ),
            2,
        )
        wages_earned = round(base_wages + tips_earned + bonus_earned, 2)
        net_cash_due = max(0.0, round(cod_collected - wages_earned, 2))

        # Check partner's recorded live values if matching orders is 0
        if orders_completed == 0 and (float(partner.get("cash_in_hand") or 0.0) > 0 or float(partner.get("total_payout_earned") or 0.0) > 0):
            cod_collected = float(partner.get("cash_in_hand") or 0.0)
            wages_earned = float(partner.get("total_payout_earned") or 0.0)
            base_wages = float(partner.get("base_wages") or wages_earned)
            tips_earned = float(partner.get("tips_earned") or partner.get("rider_tips") or 0.0)
            bonus_earned = float(partner.get("bonus_earned") or 0.0)
            net_cash_due = float(
                partner.get("net_cash_due")
                if partner.get("net_cash_due") is not None
                else max(0.0, cod_collected - wages_earned)
            )

        courier_dues_to_platform = net_cash_due
        platform_dues_to_courier = max(0.0, round(wages_earned - cod_collected, 2))
        p_upi = str(
            partner.get("payout_upi_id")
            or partner.get("settlement_upi_id")
            or partner.get("upi_id")
            or partner.get("vpa")
            or (f"{p_phone}@ybl" if p_phone else "")
        ).strip()
        wage_payout_status = partner.get("wage_payout_status") or (
            "DISBURSED" if partner.get("wage_disbursed_at") else ("PENDING" if (courier_dues_to_platform == 0 and wages_earned > 0) else "CLEAR")
        )
        wage_disbursed_utr = str(partner.get("wage_disbursed_utr") or "")

        is_locked = bool(partner.get("is_locked")) if partner.get("is_locked") is not None else (net_cash_due >= 500.0)
        if is_locked:
            status = "LOCKED"
            locked_count += 1
        elif net_cash_due >= 400.0:
            status = "APPROACHING_LIMIT"
        else:
            status = "ACTIVE"

        total_cod += cod_collected
        total_wages += wages_earned
        total_due += net_cash_due

        courier_results.append({
            "id": p_id,
            "name": p_name,
            "phone": p_phone,
            "email": partner.get("email") or "",
            "vehicle": partner.get("vehicle") or partner.get("vehicle_type") or "Bike",
            "orders_completed": orders_completed,
            "cod_collected": cod_collected,
            "wages_earned": wages_earned,
            "base_wages": base_wages,
            "tips_earned": tips_earned,
            "bonus_earned": bonus_earned,
            "upi_id": p_upi,
            "courier_dues_to_platform": courier_dues_to_platform,
            "platform_dues_to_courier": platform_dues_to_courier,
            "wage_payout_status": wage_payout_status,
            "wage_disbursed_utr": wage_disbursed_utr,
            "net_cash_due_to_admin": net_cash_due,
            "is_locked": is_locked,
            "status": status,
            "remittance_status": "DUES_PENDING" if net_cash_due > 0 else "CLEAR",
            "settlement_date": date_prefix,
            # Standard non-null financial attributes
            "items_subtotal": 0.0,
            "gst": 0.0,
            "delivery_fee": float(wages_earned),
            "platform_fee": 0.0,
            "commission_amount": 0.0,
            "net_payout": float(wages_earned),
            "total_amount": float(cod_collected),
        })

    return {
        "couriers": courier_results,
        "riders": courier_results,
        "summary": {
            "total_cod_collected": round(total_cod, 2),
            "total_wages_earned": round(total_wages, 2),
            "net_cash_due_to_admin": round(total_due, 2),
            "locked_couriers_count": locked_count,
        },
        "date": date_prefix,
    }


@router.post("/settlements/couriers/{courier_id}/remit")
@router.post("/settlements/couriers/{courier_id}/acknowledge-remittance")
async def acknowledge_courier_settlement_remittance(
    courier_id: str,
    current_user: Annotated[dict, Depends(require_roles(ADMIN))],
    payload: dict | None = None,
):
    """
    Admin acknowledges courier physical cash remittance, clearing or reducing physical CIH.
    """
    from datetime import datetime as dt, timezone as dt_tz
    admin_email = (
        current_user.get("email") or current_user.get("sub") or "admin@campusbite.in"
    ).strip().lower()

    payload = payload or {}
    query = _id_filter(courier_id)
    partner_doc = await database["delivery_partners"].find_one(query)
    if not partner_doc:
        partner_doc = await database["delivery_partners"].find_one({"phone": courier_id})

    if not partner_doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Courier partner not found",
        )

    amount = float(payload.get("amount") or 0.0)
    utr = str(payload.get("utr") or f"CASH/{dt.now().strftime('%Y%m%d%H%M%S')}")

    current_cih = float(partner_doc.get("cash_in_hand") or 0.0)
    current_earned = float(partner_doc.get("total_payout_earned") or 0.0)
    current_due = float(
        partner_doc.get("net_cash_due")
        if partner_doc.get("net_cash_due") is not None
        else max(0.0, current_cih - current_earned)
    )

    remit_amount = amount if amount > 0 else current_due
    new_cih = max(0.0, current_cih - remit_amount)
    new_due = max(0.0, new_cih - current_earned)
    is_locked = new_due >= 500.00
    total_remitted = float(partner_doc.get("total_remitted") or 0.0) + remit_amount

    await database["delivery_partners"].update_one(
        {"_id": partner_doc["_id"]},
        {
            "$set": {
                "cash_in_hand": round(new_cih, 2),
                "net_cash_due": round(new_due, 2),
                "total_remitted": round(total_remitted, 2),
                "is_locked": is_locked,
            }
        },
    )

    remittance_record = {
        "rider_id": str(partner_doc["_id"]),
        "rider_name": partner_doc.get("name") or "",
        "rider_phone": partner_doc.get("phone") or "",
        "amount": remit_amount,
        "utr": utr,
        "approved_by": admin_email,
        "approved_at": dt.now(dt_tz.utc).isoformat(),
        "status": "APPROVED",
    }
    await database["rider_remittances"].insert_one(remittance_record)

    await log_admin_action(
        admin_email=admin_email,
        action="acknowledge_courier_remittance",
        resource="delivery_partners",
        resource_id=str(partner_doc["_id"]),
        metadata={"amount": remit_amount, "utr": utr, "new_due": new_due},
    )

    return {
        "success": True,
        "message": f"Remittance of ₹{remit_amount:.2f} acknowledged for {partner_doc.get('name')}",
        "net_cash_due": round(new_due, 2),
        "is_locked": is_locked,
    }


@router.post("/settlements/couriers/{courier_id}/clear-wage-payout")
@router.post("/settlements/couriers/{courier_id}/disburse-wages")
async def clear_courier_wage_payout(
    courier_id: str,
    current_user: Annotated[dict, Depends(require_roles(ADMIN))],
    payload: dict | None = None,
):
    """
    Admin clears courier wage payout / records disbursal UTR when platform owes wages.
    """
    from datetime import datetime as dt, timezone as dt_tz
    admin_email = (
        current_user.get("email") or current_user.get("sub") or "admin@campusbite.in"
    ).strip().lower()

    payload = payload or {}
    query = _id_filter(courier_id)
    partner_doc = await database["delivery_partners"].find_one(query)
    if not partner_doc:
        partner_doc = await database["delivery_partners"].find_one({"phone": courier_id})

    if not partner_doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Courier partner not found",
        )

    amount = float(payload.get("amount") or payload.get("wages_earned") or 0.0)
    utr = str(payload.get("utr") or payload.get("transaction_ref") or f"WAGE/{dt.now().strftime('%Y%m%d%H%M%S')}")
    disbursed_at = dt.now(dt_tz.utc).isoformat()

    await database["delivery_partners"].update_one(
        {"_id": partner_doc["_id"]},
        {
            "$set": {
                "wage_payout_status": "DISBURSED",
                "wage_disbursed_utr": utr,
                "wage_disbursed_at": disbursed_at,
                "wage_disbursed_amount": amount,
            }
        },
    )

    disbursal_record = {
        "rider_id": str(partner_doc["_id"]),
        "rider_name": partner_doc.get("name") or "",
        "rider_phone": partner_doc.get("phone") or "",
        "amount": amount,
        "utr": utr,
        "disbursed_by": admin_email,
        "disbursed_at": disbursed_at,
        "status": "DISBURSED",
    }
    await database["courier_wage_disbursals"].insert_one(disbursal_record)

    await log_admin_action(
        admin_email=admin_email,
        action="clear_courier_wage_payout",
        resource="delivery_partners",
        resource_id=str(partner_doc["_id"]),
        metadata={"amount": amount, "utr": utr, "rider_id": str(partner_doc["_id"])},
    )

    return {
        "success": True,
        "message": f"Wage payout of ₹{amount:.2f} disbursed for {partner_doc.get('name')} (UTR: {utr})",
        "wage_payout_status": "DISBURSED",
        "wage_disbursed_utr": utr,
    }


@router.patch("/couriers/{courier_id}/toggle-lockout")
@router.patch("/admin/couriers/{courier_id}/toggle-lockout")
@router.post("/couriers/{courier_id}/toggle-lockout")
async def toggle_courier_lockout(
    courier_id: str,
    current_user: Annotated[dict, Depends(require_roles(ADMIN))] = None,
):
    """
    Admin toggle to manually block or unblock courier runner lockout state.
    """
    from fastapi import HTTPException

    query = _id_filter(courier_id)
    col_name = "couriers"
    courier = None

    if database is not None and "couriers" in database:
        courier = await database["couriers"].find_one(query)

    if not courier and database is not None:
        courier = await database["delivery_partners"].find_one(query)
        col_name = "delivery_partners"

    if not courier and database is not None:
        courier = await database["delivery_partners"].find_one({
            "$or": [{"phone": courier_id}, {"id": courier_id}, {"email": courier_id}]
        })
        col_name = "delivery_partners"

    if not courier:
        raise HTTPException(status_code=404, detail="Courier not found")

    new_status = not bool(courier.get("is_locked", False))
    target_id = courier["_id"]
    update_data = {
        "is_locked": new_status,
        "lockout_reason": "Admin manual override" if new_status else None,
        "status": "LOCKED" if new_status else "ACTIVE",
    }

    await database[col_name].update_one(
        {"_id": target_id},
        {"$set": update_data},
    )

    admin_email = (current_user.get("email") or "admin@campusbite.in") if current_user else "admin@campusbite.in"
    await log_admin_action(
        admin_email=admin_email,
        action="courier.toggle_lockout",
        resource=col_name,
        resource_id=str(target_id),
        metadata={"is_locked": new_status},
    )

    return {"success": True, "is_locked": new_status}


@router.get("/settlements/daily-summary")
@router.get("/canteen-settlements/daily-summary")
async def get_canteen_daily_settlement_summary_endpoint(
    _: Annotated[dict, Depends(require_roles(ADMIN))],
    date: Annotated[str | None, Query()] = None,
):
    """
    Returns aggregated daily settlement summary for all canteens for the 9:00 PM batch run.
    """
    from app.services.settlement_service import get_daily_canteen_settlement_summary
    return await get_daily_canteen_settlement_summary(target_date=date)


@router.post("/settlements/trigger-payout")
@router.post("/canteen-settlements/trigger-payout")
async def trigger_canteen_batch_payout_endpoint(
    payload: dict,
    current_user: Annotated[dict, Depends(require_roles(ADMIN))],
):
    """
    Executes and records the 9:00 PM batch payout confirmation for canteens.
    """
    from app.services.settlement_service import trigger_canteen_batch_payout
    admin_email = (
        current_user.get("email") or current_user.get("sub") or "admin@campusbite.in"
    ).strip().lower()

    settlement_date = payload.get("settlement_date")
    batch_reference = payload.get("batch_reference") or payload.get("transaction_ref") or payload.get("utr")
    restaurant_emails = payload.get("restaurant_emails")

    result = await trigger_canteen_batch_payout(
        settlement_date=settlement_date,
        batch_reference=batch_reference,
        restaurant_emails=restaurant_emails,
        admin_email=admin_email,
    )

    await log_admin_action(
        admin_email=admin_email,
        action="trigger_canteen_9pm_payout",
        resource="canteen_settlements",
        resource_id=settlement_date or "today",
        metadata=result,
    )

    return result


@router.get("/settlements/{canteen_id}/export")
@router.get("/canteen-settlements/{canteen_id}/export")
async def export_canteen_settlement_endpoint(
    canteen_id: str,
    _: Annotated[dict, Depends(require_roles(ADMIN))],
    date: Annotated[str | None, Query()] = None,
    format: Annotated[str, Query()] = "csv",
):
    """
    Generates downloadable CSV or JSON daily settlement summary for a canteen.
    """
    from fastapi.responses import PlainTextResponse
    from app.services.settlement_service import generate_canteen_settlement_export

    result = await generate_canteen_settlement_export(
        canteen_id_or_email=canteen_id,
        target_date=date,
        format_type=format,
    )

    if format.lower() == "json":
        return result

    return PlainTextResponse(
        content=result,
        media_type="text/csv",
        headers={
            "Content-Disposition": f"attachment; filename=settlement_{canteen_id}_{date or 'today'}.csv"
        },
    )


@router.post("/canteen-settlements")
async def record_canteen_settlement(
    payload: dict,
    current_user: Annotated[dict, Depends(require_roles(ADMIN))],
):
    """
    Records a completed 9:00 PM consolidated UPI daily settlement for a canteen/restaurant.
    """
    import datetime

    admin_email = (
        current_user.get("email") or current_user.get("sub") or ""
    ).strip().lower()

    restaurant_email = payload.get("restaurant_email") or ""
    restaurant_name = payload.get("restaurant_name") or ""
    settlement_date = payload.get("settlement_date") or datetime.date.today().isoformat()
    amount = float(payload.get("amount") or 0.0)
    orders_count = int(payload.get("orders_count") or 0)
    transaction_ref = payload.get("transaction_ref") or f"UPI/{datetime.datetime.now().strftime('%Y%m%d%H%M%S')}"
    upi_id = payload.get("upi_id") or ""

    record = {
        "restaurant_email": restaurant_email,
        "restaurant_name": restaurant_name,
        "settlement_date": settlement_date,
        "amount": amount,
        "net_payable_subtotal": amount,
        "net_disbursed": amount,
        "orders_count": orders_count,
        "transaction_ref": transaction_ref,
        "upi_id": upi_id,
        "settled_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "settled_by": admin_email,
        "status": "Settled",
    }

    # Upsert daily settlement record
    await database["canteen_settlements"].update_one(
        {
            "restaurant_email": restaurant_email,
            "settlement_date": settlement_date,
        },
        {"$set": record},
        upsert=True,
    )

    await log_admin_action(
        admin_email=admin_email,
        action="settle_canteen_daily_upi",
        resource="canteen_settlements",
        resource_id=restaurant_email,
        metadata={
            "restaurant_email": restaurant_email,
            "amount": amount,
            "transaction_ref": transaction_ref,
            "settlement_date": settlement_date,
        },
    )

    return {
        "success": True,
        "message": f"Settlement recorded for {restaurant_name or restaurant_email}",
        "settlement": record,
    }


@router.get("/settlements")
@router.get("/canteen-settlements")
async def list_canteen_settlements(
    current_user: Annotated[
        dict, Depends(require_roles(ADMIN, RESTAURANT_OWNER))
    ],
    date: Annotated[str | None, Query()] = None,
):
    """
    Lists canteen daily settlement records.
    """
    role = current_user.get("role")
    user_email = (
        current_user.get("email") or current_user.get("sub") or ""
    ).strip().lower()

    query = {}
    if role == RESTAURANT_OWNER:
        query["restaurant_email"] = user_email
    if date:
        query["settlement_date"] = date

    cursor = database["canteen_settlements"].find(query).sort("settled_at", -1)
    settlements = []
    async for doc in cursor:
        doc["_id"] = str(doc.get("_id", ""))
        settlements.append(doc)

    return {"settlements": settlements}


@router.get("/riders/cih-oversight")
async def get_rider_cih_oversight(
    _: Annotated[dict, Depends(require_roles(ADMIN))],
):
    """
    Returns platform-wide Courier Cash-in-Hand (CIH) oversight records with hard lockout detection.
    Computes status:
      - LOCKED: net_cash_due >= 500.00
      - APPROACHING_LIMIT: net_cash_due >= 400.00 and net_cash_due < 500.00
      - ACTIVE: net_cash_due < 400.00
    """
    cursor = database["delivery_partners"].find({}).sort("name", 1)
    partners = await cursor.to_list(None)

    total_cash_collected = 0.0
    total_wages_kept = 0.0
    total_cih_held = 0.0
    locked_count = 0
    approaching_count = 0
    active_count = 0

    rider_records = []
    for doc in partners:
        phone = doc.get("phone") or ""
        doc_id = str(doc.get("_id", ""))
        name = doc.get("name") or doc.get("full_name") or "Courier"
        email = doc.get("email") or ""
        vehicle = doc.get("vehicle") or doc.get("vehicle_type") or "Bike"
        vehicle_number = doc.get("vehicle_number") or ""

        cash_collected = float(doc.get("cash_in_hand") or 0.0)
        wages_kept = float(doc.get("total_payout_earned") or 0.0)

        if doc.get("net_cash_due") is not None:
            net_due = float(doc.get("net_cash_due") or 0.0)
        else:
            net_due = max(0.0, cash_collected - wages_kept)

        is_locked = net_due >= 500.00
        excess_amount = max(0.0, net_due - 500.00)

        if is_locked:
            cih_status = "LOCKED"
            locked_count += 1
        elif net_due >= 400.00:
            cih_status = "APPROACHING_LIMIT"
            approaching_count += 1
        else:
            cih_status = "ACTIVE"
            active_count += 1

        total_cash_collected += cash_collected
        total_wages_kept += wages_kept
        total_cih_held += net_due

        rider_records.append({
            "id": doc_id,
            "name": name,
            "phone": phone,
            "email": email,
            "vehicle": vehicle,
            "vehicle_number": vehicle_number,
            "orders_delivered": int(
                doc.get("total_deliveries")
                or doc.get("completed_orders")
                or doc.get("completed_deliveries")
                or 0
            ),
            "cash_collected": round(cash_collected, 2),
            "wages_kept": round(wages_kept, 2),
            "net_cash_due": round(net_due, 2),
            "net_due": round(net_due, 2),
            "max_limit": 500.00,
            "is_locked": is_locked,
            "excess_amount": round(excess_amount, 2),
            "status": cih_status,
            "remittance_status": "DUES_PENDING" if net_due > 0 else "CLEAR",
            "approved_remittances": float(doc.get("total_remitted") or 0.0),
        })

    return {
        "total_cash_collected": round(total_cash_collected, 2),
        "total_campus_cih": round(total_cih_held, 2),
        "total_cih_held": round(total_cih_held, 2),
        "total_wages_kept": round(total_wages_kept, 2),
        "net_unremitted_dues": round(total_cih_held, 2),
        "locked_riders_count": locked_count,
        "approaching_limit_count": approaching_count,
        "active_riders_count": active_count,
        "riders": rider_records,
    }


@router.post("/riders/{rider_id}/remittance/approve")
async def approve_rider_remittance_endpoint(
    rider_id: str,
    payload: dict,
    current_user: Annotated[dict, Depends(require_roles(ADMIN))],
):
    """
    Approves a courier cash remittance (UTR verification), drops net cash due,
    and unblocks the courier immediately if net_cash_due < ₹500.
    """
    import datetime

    admin_email = (
        current_user.get("email") or current_user.get("sub") or ""
    ).strip().lower()

    query = _id_filter(rider_id)
    partner_doc = await database["delivery_partners"].find_one(query)
    if not partner_doc:
        partner_doc = await database["delivery_partners"].find_one({"phone": rider_id})

    if not partner_doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Courier partner not found",
        )

    amount = float(payload.get("amount") or 0.0)
    utr = str(payload.get("utr") or f"UPI/{datetime.datetime.now().strftime('%Y%m%d%H%M%S')}")

    current_cih = float(partner_doc.get("cash_in_hand") or 0.0)
    current_earned = float(partner_doc.get("total_payout_earned") or 0.0)
    current_net_due = float(
        partner_doc.get("net_cash_due")
        if partner_doc.get("net_cash_due") is not None
        else max(0.0, current_cih - current_earned)
    )

    remit_amount = amount if amount > 0 else current_net_due
    new_cih = max(0.0, current_cih - remit_amount)
    new_net_due = max(0.0, new_cih - current_earned)
    is_locked = new_net_due >= 500.00
    excess_amount = max(0.0, new_net_due - 500.00)

    total_remitted = float(partner_doc.get("total_remitted") or 0.0) + remit_amount

    await database["delivery_partners"].update_one(
        {"_id": partner_doc["_id"]},
        {
            "$set": {
                "cash_in_hand": round(new_cih, 2),
                "net_cash_due": round(new_net_due, 2),
                "total_remitted": round(total_remitted, 2),
                "is_locked": is_locked,
            }
        },
    )

    remittance_record = {
        "rider_id": str(partner_doc["_id"]),
        "rider_name": partner_doc.get("name") or "",
        "rider_phone": partner_doc.get("phone") or "",
        "amount": remit_amount,
        "utr": utr,
        "approved_by": admin_email,
        "approved_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "status": "APPROVED",
    }
    await database["rider_remittances"].insert_one(remittance_record)

    await log_admin_action(
        admin_email=admin_email,
        action="approve_rider_remittance",
        resource="delivery_partners",
        resource_id=str(partner_doc["_id"]),
        metadata={
            "phone": partner_doc.get("phone"),
            "amount": remit_amount,
            "utr": utr,
            "new_net_due": new_net_due,
            "is_locked": is_locked,
        },
    )

    return {
        "success": True,
        "message": f"Remittance of ₹{remit_amount:.2f} approved (UTR: {utr}). Rider unlocked.",
        "net_cash_due": round(new_net_due, 2),
        "is_locked": is_locked,
        "excess_amount": round(excess_amount, 2),
        "status": "ACTIVE" if not is_locked else ("APPROACHING_LIMIT" if new_net_due >= 400.0 else "LOCKED"),
    }


@router.get("/remittances")
async def list_rider_remittances(
    current_user: Annotated[dict, Depends(require_roles(ADMIN))],
    status_filter: Annotated[str | None, Query(alias="status")] = None,
):
    """Lists runner-submitted Cash-in-Hand remittances (optionally filtered by status)."""
    query: dict[str, Any] = {}
    if status_filter and status_filter.strip().upper() != "ALL":
        query["status"] = status_filter.strip().upper()

    cursor = database["rider_remittances"].find(query).sort("submitted_at", -1)
    docs = await cursor.to_list(length=200)

    items = []
    for doc in docs:
        submitted = doc.get("submitted_at") or doc.get("approved_at") or doc.get("rejected_at")
        if hasattr(submitted, "isoformat"):
            submitted = submitted.isoformat()
        items.append({
            "id": str(doc.get("_id") or ""),
            "rider_id": str(doc.get("rider_id") or ""),
            "rider_name": doc.get("rider_name") or "",
            "phone": doc.get("phone") or doc.get("rider_phone") or "",
            "amount": round(float(doc.get("amount") or 0.0), 2),
            "utr_number": str(doc.get("utr_number") or doc.get("utr") or ""),
            "status": str(doc.get("status") or "PENDING_VERIFICATION"),
            "notes": doc.get("notes") or "",
            "submitted_at": submitted,
            "rejection_reason": doc.get("rejection_reason") or "",
        })

    return {"items": items, "total": len(items)}


@router.post("/remittances/{remittance_id}/approve")
async def approve_pending_remittance(
    remittance_id: str,
    current_user: Annotated[dict, Depends(require_roles(ADMIN))],
):
    """
    Atomically approves a PENDING_VERIFICATION runner remittance and decrements
    the runner's CIH dues once. Concurrent or repeat approvals return HTTP 409.
    """
    import datetime
    from pymongo import ReturnDocument

    admin_email = (
        current_user.get("email") or current_user.get("sub") or ""
    ).strip().lower()

    remit_filter: dict[str, Any] = {
        **_id_filter(remittance_id),
        "status": "PENDING_VERIFICATION",
    }

    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    claimed_remit = await database["rider_remittances"].find_one_and_update(
        remit_filter,
        {
            "$set": {
                "status": "APPROVED",
                "approved_by": admin_email,
                "approved_at": now_iso,
            }
        },
        return_document=ReturnDocument.AFTER,
    )

    if not claimed_remit:
        existing = await database["rider_remittances"].find_one(_id_filter(remittance_id))
        if not existing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Remittance record not found.",
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Remittance already processed (status: {existing.get('status')}).",
        )

    remit_amount = round(float(claimed_remit.get("amount") or 0.0), 2)
    rider_phone = str(claimed_remit.get("phone") or claimed_remit.get("rider_phone") or "").strip()
    rider_id = str(claimed_remit.get("rider_id") or "").strip()
    utr = str(claimed_remit.get("utr_number") or claimed_remit.get("utr") or "").strip()

    partner_doc = None
    if rider_phone:
        partner_doc = await database["delivery_partners"].find_one({"phone": rider_phone})
    if not partner_doc and rider_id:
        partner_doc = await database["delivery_partners"].find_one(_id_filter(rider_id))

    new_net_due = 0.0
    is_locked = False
    if partner_doc:
        current_cih = float(partner_doc.get("cash_in_hand") or 0.0)
        current_earned = float(partner_doc.get("total_payout_earned") or 0.0)
        new_cih = max(0.0, round(current_cih - remit_amount, 2))
        new_net_due = max(0.0, round(new_cih - current_earned, 2))
        is_locked = new_net_due >= 500.0
        total_remitted = round(float(partner_doc.get("total_remitted") or 0.0) + remit_amount, 2)

        await database["delivery_partners"].update_one(
            {"_id": partner_doc["_id"]},
            {
                "$set": {
                    "cash_in_hand": new_cih,
                    "net_cash_due": new_net_due,
                    "total_remitted": total_remitted,
                    "is_locked": is_locked,
                }
            },
        )

    await log_admin_action(
        admin_email=admin_email,
        action="approve_pending_rider_remittance",
        resource="rider_remittances",
        resource_id=str(claimed_remit.get("_id") or remittance_id),
        metadata={
            "phone": rider_phone,
            "amount": remit_amount,
            "utr": utr,
            "new_net_due": new_net_due,
            "is_locked": is_locked,
        },
    )

    return {
        "success": True,
        "id": str(claimed_remit.get("_id") or remittance_id),
        "status": "APPROVED",
        "amount": remit_amount,
        "utr_number": utr,
        "net_cash_due": new_net_due,
        "is_locked": is_locked,
        "message": f"Remittance of ₹{remit_amount:.2f} (UTR: {utr}) approved.",
    }


@router.post("/remittances/{remittance_id}/reject")
async def reject_pending_remittance(
    remittance_id: str,
    current_user: Annotated[dict, Depends(require_roles(ADMIN))],
    payload: dict | None = None,
):
    """Atomically rejects a PENDING_VERIFICATION runner remittance without touching CIH dues."""
    import datetime
    from pymongo import ReturnDocument

    admin_email = (
        current_user.get("email") or current_user.get("sub") or ""
    ).strip().lower()
    reason = str((payload or {}).get("reason") or "").strip()
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()

    updated = await database["rider_remittances"].find_one_and_update(
        {**_id_filter(remittance_id), "status": "PENDING_VERIFICATION"},
        {
            "$set": {
                "status": "REJECTED",
                "rejected_by": admin_email,
                "rejected_at": now_iso,
                "rejection_reason": reason,
            }
        },
        return_document=ReturnDocument.AFTER,
    )

    if not updated:
        existing = await database["rider_remittances"].find_one(_id_filter(remittance_id))
        if not existing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Remittance record not found.",
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Remittance already processed (status: {existing.get('status')}).",
        )

    await log_admin_action(
        admin_email=admin_email,
        action="reject_pending_rider_remittance",
        resource="rider_remittances",
        resource_id=str(updated.get("_id") or remittance_id),
        metadata={"reason": reason},
    )

    return {
        "success": True,
        "id": str(updated.get("_id") or remittance_id),
        "status": "REJECTED",
        "rejection_reason": reason,
        "message": "Remittance rejected. Rider CIH dues were left unchanged.",
    }


@router.post("/system/purge-test-data")
async def purge_test_data(
    current_user: Annotated[dict, Depends(require_roles(ADMIN))],
):
    """
    Master Admin Reset Endpoint:
    - Wipes test orders, settlements, payouts, remittances.
    - Resets courier stats (cash_in_hand: 0.0, orders_completed: 0, is_locked: False).
    - Returns {"success": True, "message": "All transactional data cleanly purged"}.
    """
    if database is not None:
        for col_name in ["orders", "settlements", "canteen_settlements", "payouts", "rider_remittances"]:
            col = _get_col(database, col_name)
            if col is not None:
                try:
                    await col.delete_many({})
                except Exception as exc:
                    logger.warning("Failed clearing collection %s during purge: %s", col_name, exc)

        dp_col = _get_col(database, "delivery_partners")
        if dp_col is not None:
            try:
                await dp_col.update_many(
                    {},
                    {
                        "$set": {
                            "cash_in_hand": 0.0,
                            "orders_completed": 0,
                            "total_deliveries": 0,
                            "completed_orders": 0,
                            "completed_deliveries": 0,
                            "delivered_today": 0,
                            "total_payout_earned": 0.0,
                            "net_cash_due": 0.0,
                            "total_remitted": 0.0,
                            "is_locked": False,
                        }
                    },
                )
            except Exception as exc:
                logger.warning("Failed resetting delivery_partners during purge: %s", exc)

    admin_email = (
        current_user.get("email") or current_user.get("sub") or "admin"
    ).strip().lower()

    try:
        await log_admin_action(
            admin_email=admin_email,
            action="purge_test_data",
            resource="system",
            resource_id="transactional_data",
            metadata={"message": "All transactional data cleanly purged"},
        )
    except Exception as exc:
        logger.warning("Failed logging purge_test_data audit action: %s", exc)

    return {
        "success": True,
        "message": "All transactional data cleanly purged",
    }


@router.post("/system/purge-all-data")
@router.post("/admin/system/purge-all-data")
async def purge_all_test_data(
    db: Any = Depends(get_database),
    admin: dict = Depends(get_current_admin_user),
):
    """
    Complete database wipe endpoint for Admin:
    - Wipes all orders, settlements, canteen_settlements, payouts.
    - Resets couriers/delivery_partners to zero balance and zero active runs.
    - Returns {"success": True, "message": "All orders and ledgers completely wiped to zero"}.
    """
    active_db = db if db is not None else database

    if active_db is not None:
        for col_name in ["orders", "settlements", "canteen_settlements", "payouts", "rider_remittances"]:
            col = _get_col(active_db, col_name)
            if col is not None:
                try:
                    await col.delete_many({})
                except Exception as exc:
                    logger.warning("Failed clearing collection %s during purge_all: %s", col_name, exc)

        # Reset couriers and delivery_partners to zero balance and zero active runs
        for col_name in ["couriers", "delivery_partners"]:
            col = _get_col(active_db, col_name)
            if col is not None:
                try:
                    await col.update_many(
                        {},
                        {
                            "$set": {
                                "cash_in_hand": 0.0,
                                "cih_balance": 0.0,
                                "net_cash_due": 0.0,
                                "collected_cod": 0.0,
                                "wages_earned": 0.0,
                                "orders_completed": 0,
                                "total_deliveries": 0,
                                "completed_orders": 0,
                                "completed_deliveries": 0,
                                "delivered_today": 0,
                                "total_payout_earned": 0.0,
                                "total_remitted": 0.0,
                                "is_locked": False,
                                "active_runs": [],
                            }
                        },
                    )
                except Exception as exc:
                    logger.warning("Failed resetting %s during purge_all: %s", col_name, exc)

    admin_email = (
        (admin or {}).get("email") or (admin or {}).get("sub") or "admin"
    ).strip().lower()

    try:
        await log_admin_action(
            admin_email=admin_email,
            action="purge_all_data",
            resource="system",
            resource_id="all_transaction_data",
            metadata={"message": "All orders and ledgers completely wiped to zero"},
        )
    except Exception as exc:
        logger.warning("Failed logging purge_all_data audit action: %s", exc)

    return {"success": True, "message": "All orders and ledgers completely wiped to zero"}


# =========================================================================
# Platform Global System Configuration & Emergency Kill-Switch
# =========================================================================

@router.get("/system/config")
@alias_router.get("/system/config")
@alias_router.get("/admin/system/config")
async def get_platform_system_config(
    db: Any = Depends(get_database),
):
    """Fetch global platform settings."""
    config = await get_system_settings(db)
    return {
        "success": True,
        "config": config,
        "is_platform_active": config.get("is_platform_active", True),
        "maintenance_message": config.get("maintenance_message"),
        "max_cod_limit": config.get("max_cod_limit", 500.0),
        "surge_fee": config.get("surge_fee", 0.0),
        "operating_hours": config.get("operating_hours", {"start": "08:00", "end": "02:00"}),
    }


@router.patch("/system/config")
@alias_router.patch("/system/config")
@alias_router.patch("/admin/system/config")
async def update_platform_system_config(
    payload: dict = Body(...),
    db: Any = Depends(get_database),
    admin: dict = Depends(get_current_admin_user),
):
    """
    Update global platform settings:
    - is_platform_active (bool)
    - maintenance_message (str)
    - surge_fee (float)
    - max_cod_limit (float)
    - operating_hours (dict)
    """
    allowed_keys = {
        "is_platform_active",
        "maintenance_message",
        "surge_fee",
        "max_cod_limit",
        "operating_hours",
    }
    update_data = {k: v for k, v in payload.items() if k in allowed_keys}
    updated = await update_system_settings(update_data, db)

    admin_email = (
        (admin or {}).get("email") or (admin or {}).get("sub") or "admin"
    ).strip().lower()

    try:
        await log_admin_action(
            admin_email=admin_email,
            action="update_system_config",
            resource="system",
            resource_id="global_config",
            metadata=update_data,
        )
    except Exception as exc:
        logger.warning("Failed logging update_system_config audit action: %s", exc)

    return {
        "success": True,
        "config": updated,
        "message": "Platform system settings updated successfully",
    }


# =========================================================================
# Canteen Admin Override & Operational Status
# =========================================================================

@router.patch("/canteens/{canteen_id}/toggle-status")
@router.patch("/restaurants/{canteen_id}/toggle-status")
@alias_router.patch("/admin/canteens/{canteen_id}/toggle-status")
@alias_router.patch("/canteens/{canteen_id}/toggle-status")
async def toggle_canteen_status(
    canteen_id: str,
    payload: dict = Body(default={}),
    db: Any = Depends(get_database),
    admin: dict = Depends(get_current_admin_user),
):
    """
    Allows Admin to force is_accepting_orders to True or False.
    """
    active_db = db if db is not None else database
    col = _get_col(active_db, "restaurants")
    if col is None:
        raise HTTPException(status_code=500, detail="Database not initialized")

    query = {"_id": ObjectId(canteen_id)} if ObjectId.is_valid(canteen_id) else {"id": canteen_id}
    canteen = await col.find_one(query)
    if not canteen:
        canteen = await col.find_one({"$or": [{"email": canteen_id}, {"restaurant_id": canteen_id}]})
        if not canteen:
            raise HTTPException(status_code=404, detail="Canteen not found")
        query = {"_id": canteen["_id"]}

    current_status = canteen.get("is_accepting_orders", True)
    new_status = payload.get("is_accepting_orders")
    if new_status is None:
        new_status = not current_status

    now_utc = datetime.now(timezone.utc)
    await col.update_one(
        query,
        {
            "$set": {
                "is_accepting_orders": bool(new_status),
                "is_open": bool(new_status),
                "updated_at": now_utc,
            }
        },
    )

    admin_email = (
        (admin or {}).get("email") or (admin or {}).get("sub") or "admin"
    ).strip().lower()
    try:
        await log_admin_action(
            admin_email=admin_email,
            action="toggle_canteen_status",
            resource="canteen",
            resource_id=str(canteen.get("_id", canteen_id)),
            metadata={"is_accepting_orders": bool(new_status)},
        )
    except Exception as exc:
        logger.warning("Failed logging toggle_canteen_status audit action canteen_id=%s error=%s", canteen_id, exc)

    return {
        "success": True,
        "canteen_id": canteen_id,
        "restaurant_id": str(canteen.get("_id", canteen_id)),
        "is_accepting_orders": bool(new_status),
        "message": f"Canteen order acceptance set to {new_status}",
    }


# =========================================================================
# Partner Verification Queue
# =========================================================================

@router.get("/partners/pending")
@alias_router.get("/admin/partners/pending")
@alias_router.get("/partners/pending")
async def get_pending_partners(
    db: Any = Depends(get_database),
    admin: dict = Depends(get_current_admin_user),
):
    """
    Return all couriers and restaurants with verification_status: 'pending'.
    """
    active_db = db if db is not None else database
    partners_col = _get_col(active_db, "delivery_partners")
    restaurants_col = _get_col(active_db, "restaurants")

    pending_filter = {
        "$or": [
            {"verification_status": {"$in": ["pending", "PENDING_VERIFICATION"]}},
            {"is_verified": False},
        ]
    }

    couriers = []
    if partners_col is not None:
        cursor = partners_col.find(pending_filter)
        raw_list = await cursor.to_list(500) if hasattr(cursor, "to_list") else []
        for c in raw_list:
            couriers.append({
                "id": str(c.get("_id", "")),
                "partner_type": "courier",
                "name": c.get("name") or c.get("full_name") or "",
                "phone": c.get("phone", ""),
                "email": c.get("email", ""),
                "vehicle": c.get("vehicle") or c.get("transit_mode") or "Bike",
                "transit_mode": c.get("transit_mode") or c.get("vehicle") or "Bicycle",
                "student_id": c.get("student_id") or (c.get("student_details", {}).get("roll_no") if isinstance(c.get("student_details"), dict) else ""),
                "roll_no": c.get("student_details", {}).get("roll_no") if isinstance(c.get("student_details"), dict) else c.get("roll_no", ""),
                "hostel": c.get("hostel_block") or (c.get("student_details", {}).get("hostel_block") if isinstance(c.get("student_details"), dict) else ""),
                "verification_status": c.get("verification_status", "pending"),
                "created_at": _iso_date(c.get("created_at")),
            })

    restaurants = []
    if restaurants_col is not None:
        cursor = restaurants_col.find(pending_filter)
        raw_list = await cursor.to_list(500) if hasattr(cursor, "to_list") else []
        for r in raw_list:
            restaurants.append({
                "id": str(r.get("_id", "")),
                "partner_type": "canteen",
                "name": r.get("name") or r.get("business_name") or "",
                "phone": r.get("phone", ""),
                "email": r.get("email", ""),
                "address": r.get("address") or r.get("stall_location") or "",
                "owner_name": r.get("owner_name") or "",
                "vendor_type": r.get("vendor_type") or "CAMPUS_CANTEEN",
                "verification_status": r.get("verification_status", "pending"),
                "created_at": _iso_date(r.get("created_at")),
            })

    items = couriers + restaurants
    return {
        "success": True,
        "count": len(items),
        "pending_couriers": couriers,
        "pending_canteens": restaurants,
        "items": items,
    }


@router.post("/partners/{partner_id}/verify")
@alias_router.post("/admin/partners/{partner_id}/verify")
@alias_router.post("/partners/{partner_id}/verify")
async def verify_partner_decision(
    partner_id: str,
    payload: dict = Body(...),
    db: Any = Depends(get_database),
    admin: dict = Depends(get_current_admin_user),
):
    """
    Accept {"decision": "approved" | "rejected", "partner_type": "courier" | "canteen"}.
    Update courier/restaurant status to 'verified'/'approved' or 'rejected'.
    """
    decision = str(payload.get("decision", "")).strip().lower()
    partner_type = str(payload.get("partner_type", "")).strip().lower()

    if decision not in ("approved", "verified", "rejected"):
        raise HTTPException(status_code=400, detail="Decision must be 'approved' or 'rejected'")

    active_db = db if db is not None else database
    is_approve = decision in ("approved", "verified")
    now_utc = datetime.now(timezone.utc)

    query = {"_id": ObjectId(partner_id)} if ObjectId.is_valid(partner_id) else {"_id": partner_id}

    if partner_type in ("courier", "delivery", "delivery_partner"):
        col = _get_col(active_db, "delivery_partners")
        if col is None:
            raise HTTPException(status_code=500, detail="Database not available")

        partner = await col.find_one(query)
        if not partner:
            partner = await col.find_one({"id": partner_id})
            if not partner:
                raise HTTPException(status_code=404, detail="Courier not found")
            query = {"_id": partner["_id"]}

        status_val = "verified" if is_approve else "rejected"
        await col.update_one(
            query,
            {
                "$set": {
                    "verification_status": status_val,
                    "is_verified": is_approve,
                    "is_active": is_approve,
                    "verified_at": now_utc if is_approve else None,
                    "rejection_reason": payload.get("rejection_reason") if not is_approve else None,
                    "updated_at": now_utc,
                }
            },
        )

        return {
            "success": True,
            "partner_id": partner_id,
            "partner_type": "courier",
            "decision": decision,
            "status": status_val,
            "message": f"Courier successfully {status_val}",
        }
    else:
        col = _get_col(active_db, "restaurants")
        if col is None:
            raise HTTPException(status_code=500, detail="Database not available")

        restaurant = await col.find_one(query)
        if not restaurant:
            restaurant = await col.find_one({"id": partner_id})
            if not restaurant:
                raise HTTPException(status_code=404, detail="Canteen not found")
            query = {"_id": restaurant["_id"]}

        status_val = "approved" if is_approve else "rejected"
        await col.update_one(
            query,
            {
                "$set": {
                    "verification_status": status_val,
                    "is_verified": is_approve,
                    "is_active": is_approve,
                    "approved_at": now_utc if is_approve else None,
                    "rejection_reason": payload.get("rejection_reason") if not is_approve else None,
                    "updated_at": now_utc,
                }
            },
        )

        return {
            "success": True,
            "partner_id": partner_id,
            "partner_type": "canteen",
            "decision": decision,
            "status": status_val,
            "message": f"Canteen successfully {status_val}",
        }


# Subscription Endpoints Re-export
from app.routes.admin_subscription import (
    get_admin_subscriptions,
    update_subscription_payment_status,
    update_subscription_status,
    delete_admin_subscription,
    serialize_sub,
)




