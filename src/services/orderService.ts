import { authJson } from "@/services/authFetch";
import {
  CANTEEN_DEFAULT_LAT,
  CANTEEN_DEFAULT_LNG,
  CAMPUS_DROP_DEFAULT_LAT,
  CAMPUS_DROP_DEFAULT_LNG,
} from "@/lib/campusConfig";
import type {
  Order,
  OrderItemPayload,
  PlaceOrderPayload,
  TrackingLocation,
} from "@/types";

export type { OrderItemPayload, PlaceOrderPayload, TrackingLocation };

export async function placeOrder(data: PlaceOrderPayload): Promise<Order> {
  const payload = {
    restaurant_email: data.restaurant_email,
    customer_name: data.customer_name,
    phone: data.phone,
    address: data.address,
    payment_method: data.payment_method || "cod",
    payment_status: "pending",
    total: data.total,
    delivery_for: data.delivery_for || "self",
    delivery_type: data.delivery_type || "HOSTEL_BATCH",
    hostel_block: data.hostel_block || null,
    tip_amount: data.tip_amount ?? 0,
    restaurant_latitude: data.restaurant_latitude ?? CANTEEN_DEFAULT_LAT,
    restaurant_longitude: data.restaurant_longitude ?? CANTEEN_DEFAULT_LNG,
    latitude: data.latitude ?? null,
    longitude: data.longitude ?? null,
    delivery_address: data.delivery_address ?? null,
    coupon_code: data.coupon_code || null,
    discount_amount: data.discount_amount ?? 0,
    fulfillment_mode:
      data.fulfillment_mode ||
      (data.delivery_type === "COUNTER_TAKEAWAY" ? "takeaway" : "delivery"),
    delivery_location: data.delivery_location || data.address,
    total_amount: data.total_amount ?? data.total,
    round_off: data.round_off ?? 0,
    items: (data.items || []).map((item) => ({
      id: String(item.id),
      name: item.name,
      price: Number(item.price),
      quantity: Number(item.quantity),
      is_budget_meal: Boolean(item.is_budget_meal),
    })),
  };

  let order: Order;
  try {
    order = await authJson<Order>("/orders/", {
      role: "customer",
      method: "POST",
      body: JSON.stringify(payload),
    });
  } catch (backendErr) {
    // If backend direct endpoint is unreachable, fallback to internal Next.js /api/orders
    try {
      const res = await fetch("/api/orders", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (res.ok) {
        order = await res.json();
      } else {
        throw backendErr;
      }
    } catch {
      throw backendErr;
    }
  }

  // Save the placed order object to localStorage for instant local retrieval
  if (typeof window !== "undefined" && order) {
    try {
      localStorage.setItem("cb_last_order", JSON.stringify(order));
      localStorage.setItem(
        "cb_active_order_id",
        order._id || (order as unknown as { id?: string }).id || ""
      );
    } catch {
      // ignore
    }
  }

  return order;
}

/** Preferred: load orders for the authenticated customer from JWT. */
export async function getMyOrders(): Promise<Order[]> {
  try {
    return await authJson<Order[]>("/orders/my", {
      role: "customer",
      cache: "no-store",
    });
  } catch (err) {
    // Fallback: Check internal API /api/orders or local storage
    try {
      const res = await fetch("/api/orders", { cache: "no-store" });
      if (res.ok) {
        const localOrders = await res.json();
        if (Array.isArray(localOrders) && localOrders.length > 0) {
          return localOrders;
        }
      }
    } catch {
      // ignore
    }

    if (typeof window !== "undefined") {
      try {
        const lastRaw = localStorage.getItem("cb_last_order");
        if (lastRaw) {
          const last = JSON.parse(lastRaw);
          if (last) return [last];
        }
      } catch {
        // ignore
      }
    }
    throw err;
  }
}

export async function getCustomerOrders(phone: string): Promise<Order[]> {
  return authJson<Order[]>(
    `/orders/customer/${encodeURIComponent(phone)}`,
    {
      role: "customer",
      cache: "no-store",
    }
  );
}

function matchesOrderId(targetId: string, order: any): boolean {
  if (!order || !targetId) return false;
  const tid = String(targetId).toLowerCase().trim();
  if (!tid) return false;
  const oId = String(order.id || "").toLowerCase().trim();
  const oMongoId = String(order._id || "").toLowerCase().trim();

  if (oId === tid || oMongoId === tid) return true;
  if (oId && (oId.endsWith(tid) || tid.endsWith(oId) || oId.includes(tid) || tid.includes(oId))) return true;
  if (oMongoId && (oMongoId.endsWith(tid) || tid.endsWith(oMongoId) || oMongoId.includes(tid) || tid.includes(oMongoId))) return true;
  return false;
}

export function findOrderInStorage(targetId: string): Order | null {
  if (typeof window === "undefined") return null;
  const isInvalidOrLast =
    !targetId ||
    targetId === "undefined" ||
    targetId === "null" ||
    targetId === "last" ||
    targetId === "latest";

  const storageKeys = ["cb_last_order", "cb_orders", "orders", "cb_active_order"];
  for (const key of storageKeys) {
    try {
      const raw = localStorage.getItem(key);
      if (!raw || raw === "undefined" || raw === "null") continue;
      const parsed = JSON.parse(raw);
      const list = Array.isArray(parsed) ? parsed : [parsed];

      if (isInvalidOrLast && list.length > 0 && list[0]) {
        return list[0];
      }

      const found = list.find((item: any) => matchesOrderId(targetId, item));
      if (found) return found;
    } catch (_) {}
  }

  // Fallback: check cb_last_order directly
  try {
    const lastRaw = localStorage.getItem("cb_last_order");
    if (lastRaw && lastRaw !== "undefined" && lastRaw !== "null") {
      const last = JSON.parse(lastRaw);
      if (last && (isInvalidOrLast || matchesOrderId(targetId, last))) {
        return last;
      }
    }
  } catch (_) {}

  return null;
}

export async function getOrderById(orderId: string): Promise<Order> {
  const isInvalidOrLast =
    !orderId ||
    orderId === "undefined" ||
    orderId === "null" ||
    orderId === "last" ||
    orderId === "latest";

  if (isInvalidOrLast) {
    const cached = findOrderInStorage(orderId);
    if (cached) return cached;
    throw new Error("Order ID is required");
  }

  // Strict 1500ms max timeout on network calls using AbortController
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), 1500);

  try {
    const data = await authJson<Order>(`/orders/${encodeURIComponent(orderId)}`, {
      role: "customer",
      cache: "no-store",
      signal: controller.signal,
    });
    clearTimeout(timeoutId);
    return data;
  } catch (err) {
    clearTimeout(timeoutId);

    // Fallback 1: Next.js internal /api/orders/[id] route with abort signal (1500ms timeout max)
    try {
      const internalController = new AbortController();
      const internalTimeout = setTimeout(() => internalController.abort(), 1500);
      const res = await fetch(`/api/orders/${encodeURIComponent(orderId)}`, {
        cache: "no-store",
        signal: internalController.signal,
      });
      clearTimeout(internalTimeout);
      if (res.ok) {
        const data = await res.json();
        if (data && (data._id || data.id)) return data;
      }
    } catch {
      // ignore
    }

    // Fallback 2: Comprehensive storage lookup via findOrderInStorage
    const stored = findOrderInStorage(orderId);
    if (stored) {
      return stored;
    }

    throw err;
  }
}

export async function getDeliveryLocation(orderId: string): Promise<TrackingLocation> {
  try {
    return await authJson<TrackingLocation>(
      `/orders/delivery/location/${encodeURIComponent(orderId)}`,
      {
        role: "customer",
        cache: "no-store",
      }
    );
  } catch (err) {
    if (typeof window !== "undefined") {
      try {
        const cachedRaw = localStorage.getItem("cb_last_order");
        if (cachedRaw && cachedRaw !== "undefined" && cachedRaw !== "null") {
          const cached = JSON.parse(cachedRaw);
          if (cached) {
            return {
              status: cached.status || "Accepted",
              restaurant_latitude: cached.restaurant?.latitude || cached.restaurant_info?.latitude || cached.restaurant_latitude || CANTEEN_DEFAULT_LAT,
              restaurant_longitude: cached.restaurant?.longitude || cached.restaurant_info?.longitude || cached.restaurant_longitude || CANTEEN_DEFAULT_LNG,
              customer_latitude: cached.latitude || CAMPUS_DROP_DEFAULT_LAT,
              customer_longitude: cached.longitude || CAMPUS_DROP_DEFAULT_LNG,
              partner_latitude: cached.delivery_partner?.latitude ?? null,
              partner_longitude: cached.delivery_partner?.longitude ?? null,
              restaurant_name: cached.restaurant?.name || cached.restaurant_info?.name || cached.restaurant_name || "Zeal Campus Eatery",
              restaurant_cuisine: cached.restaurant_cuisine || "Campus Dining",
              restaurant_address: cached.restaurant?.address || cached.restaurant_info?.address || cached.restaurant?.stall_location || "Zeal College Campus, Narhe",
              restaurant_phone: cached.restaurant?.phone || cached.restaurant_info?.phone || cached.restaurant_phone || "",
              delivery_partner_name: cached.delivery_partner?.name || "Delivery Partner",
              delivery_partner_phone: cached.delivery_partner?.phone || "",
              delivery_partner_vehicle: cached.delivery_partner?.vehicle || "",
              customer_name: cached.customer_name || "Student",
              customer_address: cached.address || "",
            };
          }
        }
      } catch {
        // ignore
      }
    }
    throw err;
  }
}

export { deleteAdminOrder } from "@/services/adminService";
export {
  updateDeliveryOrderStatus,
  updateOrderStatus,
  getCourierLiveLocation,
  streamCourierGPSLocation,
} from "@/services/deliveryService";
export type {
  CourierLocationPayload,
  CourierLocationResponse,
  CourierTrackingInfo,
} from "@/services/deliveryService";



