from datetime import datetime, UTC
import re

from bson import ObjectId
from bson.errors import InvalidId

from app.core.logging import get_logger
from app.db.database import database
from app.schemas.order import Order, OrderCreate, OrderCreateRequest

logger = get_logger(__name__)
order_collection = database["orders"]


def get_object_id(order_id: str):
    if not order_id:
        return None
    try:
        return ObjectId(str(order_id).strip())
    except (InvalidId, TypeError, ValueError):
        return None


def calculate_order_financials(
    items: list,
    delivery_fee: float = 15.0,
    platform_fee: float = 3.0,
) -> dict:
    safe_items = items if isinstance(items, list) else []

    # Sum up item price * quantity
    items_subtotal = sum(
        float(item.get("price", 0)) * int(item.get("quantity", 1))
        for item in safe_items
    )

    gst = round(items_subtotal * 0.05, 2)  # 5% food GST
    total_amount = round(items_subtotal + gst + float(delivery_fee) + float(platform_fee), 2)

    return {
        "items_subtotal": round(items_subtotal, 2),
        "gst": gst,
        "delivery_fee": float(delivery_fee),
        "platform_fee": float(platform_fee),
        "total_amount": total_amount,
        "commission_amount": round(items_subtotal * 0.18, 2),  # 18% canteen take rate
    }


def normalize_order_financials(order: dict) -> dict:
    """Ensures non-null float defaults for all standard financial breakdown attributes,
    preserving ALL existing fields of the order and guaranteeing list defaults."""
    if not order or not isinstance(order, dict):
        return {} if not order else order

    # Work on a copy/in-place so existing fields are NEVER dropped
    normalized = dict(order)

    # Ensure essential array fields are guaranteed lists (prevent .length crash)
    items = normalized.get("items") if isinstance(normalized.get("items"), list) else []
    normalized["items"] = items
    normalized["timeline"] = (
        normalized.get("timeline") if isinstance(normalized.get("timeline"), list) else []
    )
    normalized["status_history"] = (
        normalized.get("status_history") if isinstance(normalized.get("status_history"), list) else []
    )

    pricing = normalized.get("pricing_breakdown") or {}

    # Delivery & Platform fees
    delivery_fee = normalized.get("delivery_fee")
    if delivery_fee is None:
        delivery_fee = pricing.get("delivery_fee") or pricing.get("deliveryFee")
    delivery_fee = float(delivery_fee or 0.0)

    platform_fee = normalized.get("platform_fee")
    if platform_fee is None:
        platform_fee = pricing.get("platform_fee") or pricing.get("platformTechFee")
    platform_fee = float(platform_fee or 0.0)

    # If items are present, dynamically calculate authoritative items_subtotal
    if items:
        calculated = calculate_order_financials(
            items=items,
            delivery_fee=delivery_fee,
            platform_fee=platform_fee,
        )
        if calculated["items_subtotal"] > 0:
            subtotal = calculated["items_subtotal"]
        else:
            subtotal = (
                normalized.get("items_subtotal")
                or normalized.get("food_subtotal")
                or pricing.get("food_subtotal")
                or pricing.get("subtotal")
                or pricing.get("items_subtotal")
                or 0.0
            )
        subtotal = float(subtotal or 0.0)

        # 2. gst
        gst = normalized.get("gst")
        if gst is None:
            gst = (
                normalized.get("restaurant_gst")
                or pricing.get("restaurant_gst")
                or pricing.get("gst")
            )
        if gst is None and subtotal > 0:
            gst = calculated["gst"]
        gst = float(gst or 0.0)

        # 5. commission_amount
        comm = normalized.get("commission_amount")
        if comm is None:
            comm = (
                normalized.get("commission")
                or pricing.get("commission")
                or pricing.get("commission_amount")
            )
        if comm is None and subtotal > 0:
            comm = calculated["commission_amount"]
        comm = float(comm or 0.0)

        # 6. total_amount
        total_val = normalized.get("total_amount")
        if total_val is None:
            total_val = normalized.get("total") or pricing.get("total")
        if total_val is None and (subtotal > 0 or delivery_fee > 0 or platform_fee > 0):
            total_val = calculated["total_amount"]
        total_val = float(total_val or 0.0)

        # 7. net_payout
        net_payout = normalized.get("net_payout")
        if net_payout is None:
            net_payout = normalized.get("canteen_net_payout") or pricing.get("canteen_net_payout")
        if net_payout is None and subtotal > 0:
            net_payout = round(subtotal - comm, 2)
        net_payout = float(net_payout or 0.0)
    else:
        # 1. items_subtotal
        subtotal = normalized.get("items_subtotal")
        if subtotal is None:
            subtotal = normalized.get("food_subtotal")
        if subtotal is None:
            subtotal = (
                pricing.get("food_subtotal")
                or pricing.get("subtotal")
                or pricing.get("items_subtotal")
            )
        subtotal = float(subtotal or 0.0)

        # 2. gst
        gst = normalized.get("gst")
        if gst is None:
            gst = (
                normalized.get("restaurant_gst")
                or pricing.get("restaurant_gst")
                or pricing.get("gst")
            )
        if gst is None and subtotal > 0:
            gst = round(subtotal * 0.05, 2)
        gst = float(gst or 0.0)

        # 5. commission_amount
        comm = normalized.get("commission_amount")
        if comm is None:
            comm = (
                normalized.get("commission")
                or pricing.get("commission")
                or pricing.get("commission_amount")
            )
        if comm is None and subtotal > 0:
            comm = round(subtotal * 0.18, 2)
        comm = float(comm or 0.0)

        # 6. total_amount
        total_val = normalized.get("total_amount")
        if total_val is None:
            total_val = normalized.get("total") or pricing.get("total")
        if total_val is None and (subtotal > 0 or delivery_fee > 0 or platform_fee > 0):
            total_val = round(subtotal + gst + delivery_fee + platform_fee, 2)
        total_val = float(total_val or 0.0)

        # 7. net_payout
        net_payout = normalized.get("net_payout")
        if net_payout is None:
            net_payout = normalized.get("canteen_net_payout") or pricing.get("canteen_net_payout")
        if net_payout is None and subtotal > 0:
            net_payout = round(subtotal - comm, 2)
        net_payout = float(net_payout or 0.0)

    normalized["items_subtotal"] = float(subtotal)
    normalized["gst"] = float(gst)
    normalized["delivery_fee"] = float(delivery_fee)
    normalized["platform_fee"] = float(platform_fee)
    normalized["commission_amount"] = float(comm)
    normalized["net_payout"] = float(net_payout)
    normalized["total_amount"] = float(total_val)
    if "total" not in normalized or normalized["total"] is None:
        normalized["total"] = float(total_val)

    # In-place synchronization
    order.update(normalized)

    return normalized


def get_order_query(order_id: str) -> dict:
    if not order_id:
        return {"_id": None}
    raw = str(order_id).strip()
    try:
        oid = ObjectId(raw)
        return {"$or": [{"_id": oid}, {"_id": raw}, {"id": raw}]}
    except (InvalidId, TypeError, ValueError, Exception):
        return {"$or": [{"_id": raw}, {"id": raw}]}


def parse_date_bound(value: str | None, *, end_of_day: bool = False) -> datetime | None:
    """Parse YYYY-MM-DD or ISO datetime into UTC-aware bound."""
    if not value or not str(value).strip():
        return None

    raw = str(value).strip()
    try:
        if len(raw) == 10 and raw[4] == "-" and raw[7] == "-":
            dt = datetime.strptime(raw, "%Y-%m-%d").replace(tzinfo=UTC)
            if end_of_day:
                return dt.replace(
                    hour=23, minute=59, second=59, microsecond=999999
                )
            return dt

        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        else:
            dt = dt.astimezone(UTC)
        return dt
    except ValueError:
        return None


def _date_range_clause(
    from_dt: datetime | None,
    to_dt: datetime | None,
) -> dict | None:
    if not from_dt and not to_dt:
        return None

    range_q: dict = {}
    if from_dt:
        range_q["$gte"] = from_dt
    if to_dt:
        range_q["$lte"] = to_dt

    # Prefer delivered_at; fall back to created_at when missing
    return {
        "$or": [
            {"delivered_at": range_q},
            {
                "$and": [
                    {
                        "$or": [
                            {"delivered_at": {"$exists": False}},
                            {"delivered_at": None},
                        ]
                    },
                    {"created_at": range_q},
                ]
            },
        ]
    }


async def create_order(data):
    result = await order_collection.insert_one(data)
    return str(result.inserted_id)


async def subscription_order_exists(
    subscription_id: str,
    order_date: str,
) -> bool:
    """True when a subscription-generated order already exists for this date."""
    count = await order_collection.count_documents(
        {
            "subscription_id": subscription_id,
            "subscription_order_date": order_date,
            "generated_by": "subscription",
        }
    )
    return count > 0


async def get_last_subscription_order_for_customer(customer_email: str) -> dict | None:
    order = await order_collection.find_one(
        {
            "customer_email": customer_email.lower(),
            "generated_by": "subscription",
        },
        sort=[("created_at", -1)],
    )
    if not order:
        return None
    order["_id"] = str(order["_id"])
    return normalize_order_financials(order)


async def get_order_by_id(order_id: str):
    if not order_id:
        return None

    order = await order_collection.find_one(get_order_query(order_id))

    if not order:
        return None

    order["_id"] = str(order["_id"])
    return normalize_order_financials(order)


async def get_orders(
    *,
    status: str | None = None,
    payment_status: str | None = None,
    payment_method: str | None = None,
    q: str | None = None,
    page: int = 1,
    limit: int = 20,
):
    """List orders newest-first with optional admin filters. Read-only query."""
    from app.core.pagination import (
        normalize_limit,
        normalize_page,
        paginated_response,
        skip_for,
    )

    query: dict = {}

    if status:
        query["status"] = status

    if payment_status:
        query["payment_status"] = payment_status

    if payment_method:
        query["payment_method"] = payment_method

    if q and q.strip():
        term = q.strip()
        escaped = re.escape(term)
        or_clauses: list[dict] = [
            {"customer_name": {"$regex": escaped, "$options": "i"}},
            {"customer_email": {"$regex": escaped, "$options": "i"}},
            {"restaurant_email": {"$regex": escaped, "$options": "i"}},
        ]

        oid = get_object_id(term)
        if oid:
            or_clauses.append({"_id": oid})

        query["$or"] = or_clauses

    safe_page = normalize_page(page)
    safe_limit = normalize_limit(limit, default=20)
    total = await order_collection.count_documents(query)
    meta_page = min(safe_page, max(1, (total + safe_limit - 1) // safe_limit or 1))

    orders = []
    cursor = (
        order_collection.find(query)
        .sort("created_at", -1)
        .skip(skip_for(meta_page, safe_limit))
        .limit(safe_limit)
    )

    async for order in cursor:
        order["_id"] = str(order["_id"])
        orders.append(normalize_order_financials(order))

    return paginated_response(
        orders, total=total, page=meta_page, limit=safe_limit
    )


async def get_customer_orders(phone: str):
    orders = []

    async for order in order_collection.find({"phone": phone}).sort(
        "created_at", -1
    ):
        order["_id"] = str(order["_id"])
        orders.append(normalize_order_financials(order))

    return orders


async def get_restaurant_orders(
    email: str,
    *,
    status: str | None = None,
    payment_status: str | None = None,
    payment_method: str | None = None,
    exclude_cancelled: bool = False,
    q: str | None = None,
    limit: int = 50,
):
    """Restaurant-scoped orders, newest first, with optional filters.

    Ensures orders with payment_method === 'online' are ONLY shown if payment_status
    is 'PAID' or 'COMPLETED' (or 'paid_online'). Unpaid, processing, or pending online
    orders are filtered out.
    """
    online_payment_regex = (
        "^(online|online_payment|upi|card|net_banking|razorpay|stripe)$"
    )
    paid_status_regex = "^(paid|completed|paid_online)$"

    ands: list[dict] = [{"restaurant_email": email}]

    if status:
        ands.append({"status": status})
    elif exclude_cancelled:
        ands.append(
            {
                "status": {
                    "$nin": [
                        "Cancelled",
                        "cancelled",
                        "CANCELLED",
                        "Rejected",
                        "rejected",
                        "REJECTED",
                    ]
                }
            }
        )

    if payment_status:
        ands.append({"payment_status": payment_status})

    if payment_method:
        norm_method = str(payment_method).strip().lower()
        is_online = (
            norm_method in [
                "online",
                "online_payment",
                "upi",
                "card",
                "net_banking",
                "razorpay",
                "stripe",
            ]
            or "online" in norm_method
            or "upi" in norm_method
            or "card" in norm_method
        )
        if is_online:
            ands.append({
                "payment_method": {
                    "$regex": online_payment_regex,
                    "$options": "i",
                }
            })
            ands.append({
                "payment_status": {
                    "$regex": paid_status_regex,
                    "$options": "i",
                }
            })
        else:
            ands.append({"payment_method": payment_method})
    else:
        # If payment_method is not specified, ensure online orders are only included
        # if payment_status is paid or completed (COD orders permitted)
        ands.append({
            "$or": [
                {
                    "payment_method": {
                        "$not": {
                            "$regex": online_payment_regex,
                            "$options": "i",
                        }
                    }
                },
                {
                    "payment_method": {
                        "$regex": online_payment_regex,
                        "$options": "i",
                    },
                    "payment_status": {
                        "$regex": paid_status_regex,
                        "$options": "i",
                    },
                },
            ]
        })

    if q and q.strip():
        term = q.strip()
        escaped = re.escape(term)
        or_clauses: list[dict] = [
            {"customer_name": {"$regex": escaped, "$options": "i"}},
            {"customer_email": {"$regex": escaped, "$options": "i"}},
        ]

        oid = get_object_id(term)
        if oid:
            or_clauses.append({"_id": oid})

        ands.append({"$or": or_clauses})

    query = {"$and": ands} if len(ands) > 1 else ands[0]

    safe_limit = max(1, min(int(limit or 50), 200))

    orders = []
    cursor = (
        order_collection.find(query).sort("created_at", -1).limit(safe_limit)
    )

    async for order in cursor:
        method = str(order.get("payment_method") or "").strip().lower()
        p_status = str(order.get("payment_status") or "").strip().lower()
        is_online = (
            method in [
                "online",
                "online_payment",
                "upi",
                "card",
                "net_banking",
                "razorpay",
                "stripe",
            ]
            or "online" in method
            or "upi" in method
            or "card" in method
            or "razorpay" in method
        )
        if is_online and p_status not in ["paid", "completed", "paid_online"]:
            continue
        if exclude_cancelled and str(order.get("status") or "").strip().lower() in [
            "cancelled",
            "rejected",
        ]:
            continue

        order["_id"] = str(order["_id"])
        orders.append(normalize_order_financials(order))

    return orders


async def get_available_orders(
    *,
    q: str | None = None,
    restaurant: str | None = None,
    payment_method: str | None = None,
    page: int = 1,
    limit: int = 20,
):
    """Unassigned Ready-for-Pickup orders, newest first, optional filters."""
    from app.core.pagination import (
        normalize_limit,
        normalize_page,
        paginated_response,
        skip_for,
    )

    query: dict = {
        "status": "Ready for Pickup",
        "$or": [
            {"delivery_partner": {"$exists": False}},
            {"delivery_partner": None},
            {"delivery_partner.phone": {"$exists": False}},
        ],
    }
    ands: list[dict] = []

    if restaurant and restaurant.strip():
        escaped = re.escape(restaurant.strip())
        ands.append(
            {
                "restaurant_email": {
                    "$regex": escaped,
                    "$options": "i",
                }
            }
        )

    if payment_method and payment_method.strip():
        method = payment_method.strip().lower()
        ands.append(
            {
                "payment_method": {
                    "$regex": f"^{re.escape(method)}$",
                    "$options": "i",
                }
            }
        )

    if q and q.strip():
        term = q.strip()
        escaped = re.escape(term)
        or_clauses: list[dict] = [
            {"customer_name": {"$regex": escaped, "$options": "i"}},
            {"customer_email": {"$regex": escaped, "$options": "i"}},
            {"restaurant_email": {"$regex": escaped, "$options": "i"}},
            {"address": {"$regex": escaped, "$options": "i"}},
        ]
        oid = get_object_id(term)
        if oid:
            or_clauses.append({"_id": oid})
        ands.append({"$or": or_clauses})

    if ands:
        query = {
            "$and": [
                {"status": "Ready for Pickup"},
                {
                    "$or": [
                        {"delivery_partner": {"$exists": False}},
                        {"delivery_partner": None},
                        {"delivery_partner.phone": {"$exists": False}},
                    ]
                },
                *ands,
            ]
        }

    safe_page = normalize_page(page)
    safe_limit = normalize_limit(limit, default=20)
    total = await order_collection.count_documents(query)
    pages = max(1, (total + safe_limit - 1) // safe_limit) if total else 1
    meta_page = min(safe_page, pages)

    orders = []
    cursor = (
        order_collection.find(query)
        .sort("created_at", -1)
        .skip(skip_for(meta_page, safe_limit))
        .limit(safe_limit)
    )

    async for order in cursor:
        order["_id"] = str(order["_id"])
        orders.append(normalize_order_financials(order))

    return paginated_response(
        orders, total=total, page=meta_page, limit=safe_limit
    )


async def get_my_customer_orders(
    customer_id: str | None,
    phone: str | None,
    email: str | None,
):
    clauses = []

    if customer_id:
        clauses.append({"customer_id": str(customer_id)})

    if phone:
        clauses.append({"phone": phone})

    if email:
        clauses.append({"customer_email": email})

    if not clauses:
        return []

    orders = []

    async for order in order_collection.find({"$or": clauses}).sort(
        "created_at", -1
    ):
        order["_id"] = str(order["_id"])
        orders.append(normalize_order_financials(order))

    return orders


async def get_delivered_orders(
    *,
    from_date: str | None = None,
    to_date: str | None = None,
    q: str | None = None,
    page: int = 1,
    limit: int = 20,
):
    """All delivered orders (admin history), newest first, optional filters."""
    from app.core.pagination import (
        normalize_limit,
        normalize_page,
        paginated_response,
        skip_for,
    )

    query: dict = {"status": "Delivered"}
    ands: list[dict] = []

    if q and q.strip():
        term = q.strip()
        escaped = re.escape(term)
        or_clauses: list[dict] = [
            {"customer_name": {"$regex": escaped, "$options": "i"}},
            {"customer_email": {"$regex": escaped, "$options": "i"}},
            {"restaurant_email": {"$regex": escaped, "$options": "i"}},
        ]
        oid = get_object_id(term)
        if oid:
            or_clauses.append({"_id": oid})
        ands.append({"$or": or_clauses})

    date_clause = _date_range_clause(
        parse_date_bound(from_date),
        parse_date_bound(to_date, end_of_day=True),
    )
    if date_clause:
        ands.append(date_clause)

    if ands:
        query["$and"] = ands

    safe_page = normalize_page(page)
    safe_limit = normalize_limit(limit, default=20)
    total = await order_collection.count_documents(query)
    pages = max(1, (total + safe_limit - 1) // safe_limit) if total else 1
    meta_page = min(safe_page, pages)

    orders = []
    cursor = (
        order_collection.find(query)
        .sort([("delivered_at", -1), ("created_at", -1)])
        .skip(skip_for(meta_page, safe_limit))
        .limit(safe_limit)
    )

    async for order in cursor:
        order["_id"] = str(order["_id"])
        orders.append(normalize_order_financials(order))

    return paginated_response(
        orders, total=total, page=meta_page, limit=safe_limit
    )


async def get_delivery_orders(
    phone: str,
    *,
    status: str | None = None,
    q: str | None = None,
    limit: int = 50,
    from_date: str | None = None,
    to_date: str | None = None,
    page: int | None = None,
):
    """Partner-scoped delivery orders, newest first, with optional filters."""
    from app.core.pagination import (
        normalize_limit,
        normalize_page,
        paginated_response,
        skip_for,
    )

    query: dict = {"delivery_partner.phone": phone}
    ands: list[dict] = []

    if status:
        query["status"] = status

    if q and q.strip():
        term = q.strip()
        escaped = re.escape(term)
        or_clauses: list[dict] = [
            {"customer_name": {"$regex": escaped, "$options": "i"}},
            {"customer_email": {"$regex": escaped, "$options": "i"}},
            {"restaurant_email": {"$regex": escaped, "$options": "i"}},
        ]

        oid = get_object_id(term)
        if oid:
            or_clauses.append({"_id": oid})

        ands.append({"$or": or_clauses})

    date_clause = _date_range_clause(
        parse_date_bound(from_date),
        parse_date_bound(to_date, end_of_day=True),
    )
    if date_clause:
        ands.append(date_clause)

    if ands:
        query["$and"] = ands

    # History (Delivered) prefers delivered_at; active orders use accepted_at
    primary_sort = (
        "delivered_at" if status == "Delivered" else "delivery_partner.accepted_at"
    )

    # Legacy list mode (My Orders) when page is omitted
    if page is None:
        safe_limit = max(1, min(int(limit or 50), 200))
        orders = []
        cursor = (
            order_collection.find(query)
            .sort([(primary_sort, -1), ("created_at", -1)])
            .limit(safe_limit)
        )
        async for order in cursor:
            order["_id"] = str(order["_id"])
            orders.append(normalize_order_financials(order))
        return orders

    safe_page = normalize_page(page)
    safe_limit = normalize_limit(limit, default=20)
    total = await order_collection.count_documents(query)
    pages = max(1, (total + safe_limit - 1) // safe_limit) if total else 1
    meta_page = min(safe_page, pages)

    orders = []
    cursor = (
        order_collection.find(query)
        .sort([(primary_sort, -1), ("created_at", -1)])
        .skip(skip_for(meta_page, safe_limit))
        .limit(safe_limit)
    )

    async for order in cursor:
        order["_id"] = str(order["_id"])
        orders.append(normalize_order_financials(order))

    return paginated_response(
        orders, total=total, page=meta_page, limit=safe_limit
    )

async def assign_delivery_partner(
    order_id: str,
    partner_name: str,
    partner_phone: str,
    partner_vehicle: str = "",
    courier_earning: float = 20.0,
    is_primary_batch_order: bool = True,
    wage_type: str = "base",
):
    if not order_id:
        return False

    order = await order_collection.find_one(get_order_query(order_id))
    if not order:
        return False

    db_id = order["_id"]

    result = await order_collection.update_one(
        {
            "_id": db_id,
            "status": "Ready for Pickup",
            "$or": [
                {"delivery_partner": {"$exists": False}},
                {"delivery_partner": None},
                {"delivery_partner.phone": {"$exists": False}},
            ],
        },
        {
            "$set": {
                "status": "Assigned",
                "delivery_partner.name": partner_name,
                "delivery_partner.phone": partner_phone,
                "delivery_partner.vehicle": partner_vehicle,
                "delivery_partner.latitude": None,
                "delivery_partner.longitude": None,
                "delivery_partner.accepted_at": datetime.now(UTC),
                "delivery_partner.last_location_update": None,
                "courier_earning": float(courier_earning),
                "delivery_partner_earning": float(courier_earning),
                "is_primary_batch_order": bool(is_primary_batch_order),
                "wage_type": wage_type,
            }
        },
    )

    return result.modified_count == 1 or result.matched_count == 1


def canonicalize_status(status: str | None) -> str:
    if not status:
        return ""
    s = str(status).lower().strip().replace("-", "_").replace("%20", " ")
    if s in ["pending"]:
        return "pending"
    if s in ["accepted", "preparing", "cooking", "in_prep", "in prep"]:
        return "preparing"
    if s in ["ready", "ready_for_pickup", "ready for pickup"]:
        return "ready"
    if s in ["assigned"]:
        return "assigned"
    if s in ["picked_up", "picked up"]:
        return "picked_up"
    if s in [
        "out_for_delivery",
        "out for delivery",
        "in transit",
        "in_transit",
    ]:
        return "out_for_delivery"
    if s in ["delivered", "completed"]:
        return "delivered"
    if s in ["cancelled", "rejected"]:
        return "cancelled"
    return s


def can_transition_to(
    current_status: str | None, new_status: str | None
) -> bool:
    curr = canonicalize_status(current_status)
    target = canonicalize_status(new_status)

    # 1. Idempotent check: If already in this logical state, permit it!
    if curr == target:
        return True

    # 2. Flexible transition matrix
    ALLOWED_TRANSITIONS = {
        "pending": {"preparing", "ready", "cancelled"},
        "preparing": {
            "ready",
            "preparing",
            "assigned",
            "picked_up",
            "out_for_delivery",
            "cancelled",
        },
        "ready": {
            "preparing",
            "assigned",
            "picked_up",
            "out_for_delivery",
            "delivered",
            "cancelled",
        },
        "assigned": {
            "assigned",
            "picked_up",
            "out_for_delivery",
            "delivered",
            "cancelled",
        },
        "picked_up": {
            "picked_up",
            "out_for_delivery",
            "delivered",
            "cancelled",
        },
        "out_for_delivery": {
            "picked_up",
            "out_for_delivery",
            "delivered",
            "cancelled",
        },
        "delivered": set(),
        "cancelled": set(),
    }

    return target in ALLOWED_TRANSITIONS.get(curr, set())


DISPLAY_STATUS_MAP: dict[str, str] = {
    "pending": "Pending",
    "preparing": "Preparing",
    "ready": "Ready for Pickup",
    "assigned": "Assigned",
    "picked_up": "Picked Up",
    "out_for_delivery": "Out for Delivery",
    "delivered": "Delivered",
    "cancelled": "Cancelled",
    "rejected": "Cancelled",
}


STATUS_NORMALIZATION_MAP: dict[str, str] = {
    "pending": "Pending",
    "placed": "Pending",
    "accepted": "Accepted",
    "preparing": "Preparing",
    "cooking": "Preparing",
    "in_prep": "Preparing",
    "in prep": "Preparing",
    "ready": "Ready for Pickup",
    "ready_for_pickup": "Ready for Pickup",
    "ready for pickup": "Ready for Pickup",
    "assigned": "Assigned",
    "picked_up": "Picked Up",
    "picked up": "Picked Up",
    "out_for_delivery": "Out for Delivery",
    "out for delivery": "Out for Delivery",
    "delivered": "Delivered",
    "completed": "Delivered",
    "cancelled": "Cancelled",
    "rejected": "Cancelled",
}


async def update_order_status(
    order_id: str,
    status: str,
    delivery_partner=None,
):
    if not order_id:
        return False

    order = await order_collection.find_one(get_order_query(order_id))

    if not order:
        return False

    db_id = order["_id"]
    current_status = str(order.get("status", "")).strip()
    canonical_current = canonicalize_status(current_status)
    canonical_target = canonicalize_status(status)

    raw_key = str(status).lower().strip().replace("-", "_")
    normalized_target = (
        STATUS_NORMALIZATION_MAP.get(raw_key)
        or STATUS_NORMALIZATION_MAP.get(raw_key.replace("_", " "))
    )
    target_display = (
        normalized_target
        or STATUS_NORMALIZATION_MAP.get(canonical_target)
        or DISPLAY_STATUS_MAP.get(canonical_target, status.strip().title())
    )

    # Idempotent status update: if already in target canonical state, succeed immediately
    if canonical_current == canonical_target:
        return True

    if not can_transition_to(current_status, status):
        return False

    update_data = {"status": target_display}

    if target_display in ["Accepted", "Preparing"] and not order.get("accepted_at"):
        update_data["accepted_at"] = datetime.now(UTC)

    if target_display == "Ready for Pickup" and not order.get("ready_at"):
        update_data["ready_at"] = datetime.now(UTC)

    if target_display == "Delivered" and not order.get("delivered_at"):
        update_data["delivered_at"] = datetime.now(UTC)

    if delivery_partner:
        update_data["delivery_partner"] = delivery_partner

    result = await order_collection.update_one(
        {"_id": db_id},
        {"$set": update_data},
    )

    if canonical_target in ["cancelled", "rejected"]:
        try:
            cand_ids = list({str(db_id), str(order_id), str(order.get("id") or "")})
            u_filter = {
                "$or": [
                    {"current_order_id": {"$in": cand_ids}},
                    {"assigned_order_id": {"$in": cand_ids}},
                    {"active_order_id": {"$in": cand_ids}},
                    {"active_run._id": {"$in": cand_ids}},
                    {"active_run.id": {"$in": cand_ids}},
                ]
            }
            u_fields = {
                "current_order_id": "",
                "active_run": "",
                "assigned_order_id": "",
                "active_order_id": "",
            }
            for c_name in ["couriers", "delivery_partners", "users"]:
                await database[c_name].update_many(u_filter, {"$unset": u_fields})

            c_phone = (
                (order.get("delivery_partner") or {}).get("phone")
                or order.get("delivery_partner_phone")
                or order.get("courier_phone")
            )
            if c_phone:
                for c_name in ["couriers", "delivery_partners", "users"]:
                    await database[c_name].update_many({"phone": c_phone}, {"$unset": u_fields})
        except Exception as exc:
            logger.warning(
                "Failed to clear courier active run fields order_id=%s error=%s",
                order_id,
                exc,
            )

    return result.matched_count > 0 or result.modified_count > 0


async def update_delivery_location(
    order_id: str,
    latitude: float,
    longitude: float,
):
    if not order_id:
        return False

    order = await order_collection.find_one(get_order_query(order_id))
    if not order:
        return False

    db_id = order["_id"]

    result = await order_collection.update_one(
        {
            "_id": db_id,
            "status": {
                "$in": ["Assigned", "Picked Up", "Out for Delivery"]
            },
        },
        {
            "$set": {
                "delivery_partner.latitude": latitude,
                "delivery_partner.longitude": longitude,
            },
            "$currentDate": {
                "delivery_partner.last_location_update": True
            },
        },
    )

    return result.modified_count == 1 or result.matched_count == 1


async def get_delivery_location(order_id: str):
    if not order_id:
        return None

    order = await order_collection.find_one(get_order_query(order_id))

    if not order:
        return None

    partner = order.get("delivery_partner", {})

    return {
        "partner_latitude": partner.get("latitude"),
        "partner_longitude": partner.get("longitude"),
        "customer_latitude": order.get("latitude"),
        "customer_longitude": order.get("longitude"),
        "restaurant_latitude": order.get("restaurant_latitude"),
        "restaurant_longitude": order.get("restaurant_longitude"),
        "last_location_update": partner.get("last_location_update"),
        "status": order.get("status"),
    }


async def get_order_otp(order_id: str):
    if not order_id:
        return None

    order = await order_collection.find_one(
        get_order_query(order_id),
        {
            "delivery_otp": 1,
            "otp_verified": 1,
            "status": 1,
        },
    )

    if not order:
        return None

    verified = bool(
        order.get("otp_verified") or order.get("status") == "Delivered"
    )

    return {
        "otp": None if verified else order.get("delivery_otp"),
        "verified": verified,
        "status": order.get("status"),
    }


async def verify_delivery_otp(order_id: str, otp):
    if not order_id:
        return False

    order = await order_collection.find_one(get_order_query(order_id))

    if not order:
        return False

    db_id = order["_id"]
    curr_status = order.get("status")
    allowed_otp_statuses = [
        "Assigned",
        "assigned",
        "Picked Up",
        "picked_up",
        "Out for Delivery",
        "out_for_delivery",
        "In Transit",
        "in transit",
    ]
    canonical = canonicalize_status(curr_status)
    if (
        curr_status not in allowed_otp_statuses
        and canonical not in ["assigned", "picked_up", "out_for_delivery"]
    ):
        return False

    if order.get("otp_verified") or order.get("status") == "Delivered":
        return False

    # Security Lockout: Max 5 failed attempts
    if order.get("failed_otp_attempts", 0) >= 5:
        return False

    stored_otp = str(order.get("delivery_otp", "")).strip()
    entered_otp = str(otp).strip()

    if not stored_otp or stored_otp != entered_otp:
        await order_collection.update_one(
            {"_id": db_id},
            {"$inc": {"failed_otp_attempts": 1}},
        )
        return False

    now = datetime.now(UTC)
    update_fields = {
        "otp_verified": True,
        "status": "Delivered",
        "delivered_at": now,
        "failed_otp_attempts": 0,
    }

    # For COD orders, OTP handover confirms cash collection at the door
    payment_method = (
        str(order.get("payment_method", ""))
        .strip()
        .lower()
        .replace("-", "_")
        .replace(" ", "_")
    )
    if (
        payment_method
        in [
            "cod",
            "cash_on_delivery",
            "cashondelivery",
            "cash",
            "cash_on_delivery_(cod)",
        ]
        or "cash" in payment_method
        or not payment_method
    ):
        update_fields["payment_status"] = "paid"
        update_fields["paid_at"] = now

    result = await order_collection.update_one(
        {
            "_id": db_id,
            "otp_verified": False,
        },
        {
            "$set": update_fields,
            "$unset": {
                "delivery_otp": "",
            },
        },
    )

    return result.modified_count == 1 or result.matched_count == 1


async def emergency_deliver_order(
    order_id: str,
    reason: str,
    actor_email: str = "",
):
    if not order_id:
        return False

    order = await order_collection.find_one(get_order_query(order_id))

    if not order:
        return False

    db_id = order["_id"]

    if order.get("status") == "Delivered" or order.get("otp_verified"):
        return False

    now = datetime.now(UTC)
    update_fields = {
        "status": "Delivered",
        "otp_verified": True,
        "delivered_at": now,
        "failed_otp_attempts": 0,
        "emergency_delivery": {
            "bypassed": True,
            "reason": reason,
            "authorized_by": actor_email,
            "bypassed_at": now,
        },
    }

    payment_method = (
        str(order.get("payment_method", ""))
        .strip()
        .lower()
        .replace("-", "_")
        .replace(" ", "_")
    )
    if (
        payment_method
        in [
            "cod",
            "cash_on_delivery",
            "cashondelivery",
            "cash",
            "cash_on_delivery_(cod)",
        ]
        or "cash" in payment_method
        or not payment_method
    ):
        update_fields["payment_status"] = "paid"
        update_fields["paid_at"] = now

    result = await order_collection.update_one(
        {"_id": db_id},
        {
            "$set": update_fields,
            "$unset": {
                "delivery_otp": "",
            },
        },
    )

    return result.modified_count == 1 or result.matched_count == 1
