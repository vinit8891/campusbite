"use client";

import {
  createContext,
  useContext,
  useState,
  useEffect,
  ReactNode,
} from "react";
import type { DeliveryMode } from "@/lib/pricingEngine";
import {
  CANTEEN_DEFAULT_LAT,
  CANTEEN_DEFAULT_LNG,
  type GeoPoint,
} from "@/lib/campusConfig";

export type DeliveryType = DeliveryMode;

type CheckoutData = {
  customer_name: string;
  phone: string;
  address: string;
  city: string;
  pincode: string;
  landmark: string;
  delivery_instructions: string;
  /** "cod" | "online" */
  payment_method: string;
  /** Customer must explicitly confirm COD before placing order. */
  cod_confirmed: boolean;
  /** Customer must confirm online payment understanding. */
  online_confirmed: boolean;

  // Delivery for
  delivery_for: "self" | "someone_else";

  // Delivery Type & Hostel Details
  delivery_type: DeliveryMode;
  hostel_block: string;
  tip_amount: number;

  // Google Maps GPS
  latitude: number | null;
  longitude: number | null;
  geo_point?: GeoPoint | null;

  // Restaurant GPS
  restaurant_email: string;
  restaurant_latitude: number;
  restaurant_longitude: number;
};

type CheckoutContextType = {
  checkout: CheckoutData;
  setCheckout: React.Dispatch<React.SetStateAction<CheckoutData>>;
};

const defaultCheckout: CheckoutData = {
  customer_name: "",
  phone: "",
  address: "",
  city: "Campus",
  pincode: "000000",
  landmark: "",
  delivery_instructions: "",

  payment_method: "cod",
  cod_confirmed: false,
  online_confirmed: false,

  delivery_for: "self",

  delivery_type: "HOSTEL_BATCH",
  hostel_block: "Hostel Block A",
  tip_amount: 0,

  latitude: null,
  longitude: null,
  geo_point: null,

  restaurant_email: "",
  restaurant_latitude: CANTEEN_DEFAULT_LAT,
  restaurant_longitude: CANTEEN_DEFAULT_LNG,
};

function normalizePaymentMethod(value: unknown): string {
  const raw = String(value || "cod")
    .trim()
    .toLowerCase()
    .replace(/[\s-]+/g, "_");
  if (
    raw === "online" ||
    raw === "online_payment" ||
    raw === "razorpay" ||
    raw.includes("upi") ||
    raw.includes("card")
  ) {
    return "online";
  }
  return "cod";
}

const CheckoutContext = createContext<CheckoutContextType | null>(null);

export function CheckoutProvider({ children }: { children: ReactNode }) {
  const [checkout, setCheckout] = useState<CheckoutData>(defaultCheckout);

  useEffect(() => {
    const saved = localStorage.getItem("checkout");

    if (saved) {
      try {
        const parsed = JSON.parse(saved);

        let parsedDeliveryType: DeliveryMode = "HOSTEL_BATCH";
        if (
          parsed.delivery_type === "STANDARD" ||
          parsed.delivery_type === "EXPRESS_DOOR" ||
          parsed.delivery_type === "COUNTER_TAKEAWAY" ||
          parsed.delivery_type === "HOSTEL_BATCH"
        ) {
          parsedDeliveryType = parsed.delivery_type;
        }

        setCheckout({
          customer_name: parsed.customer_name || "",
          phone: parsed.phone || "",
          address: parsed.address || "",
          city: parsed.city || "Campus",
          pincode: parsed.pincode || "000000",
          landmark: parsed.landmark || "",
          delivery_instructions: parsed.delivery_instructions || "",
          payment_method: normalizePaymentMethod(parsed.payment_method),
          cod_confirmed: false,
          online_confirmed: false,
          delivery_for: parsed.delivery_for || "self",
          delivery_type: parsedDeliveryType,
          hostel_block: parsed.hostel_block || "Hostel Block A",
          tip_amount: Number(parsed.tip_amount || 0),
          latitude: parsed.latitude ?? null,
          longitude: parsed.longitude ?? null,
          geo_point: parsed.geo_point ?? null,
          restaurant_email: parsed.restaurant_email || "",
          restaurant_latitude: parsed.restaurant_latitude ?? CANTEEN_DEFAULT_LAT,
          restaurant_longitude: parsed.restaurant_longitude ?? CANTEEN_DEFAULT_LNG,
        });
      } catch (error) {
        console.error("Invalid checkout data", error);
      }
    }
  }, []);

  useEffect(() => {
    localStorage.setItem("checkout", JSON.stringify(checkout));
  }, [checkout]);

  return (
    <CheckoutContext.Provider
      value={{
        checkout,
        setCheckout,
      }}
    >
      {children}
    </CheckoutContext.Provider>
  );
}

export function useCheckout() {
  const context = useContext(CheckoutContext);

  if (!context) {
    throw new Error("useCheckout must be used inside CheckoutProvider");
  }

  return context;
}
