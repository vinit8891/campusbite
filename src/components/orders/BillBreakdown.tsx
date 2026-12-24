"use client";

import React from "react";
import type { Order } from "@/types/orders";
import { formatINR } from "@/lib/formatters";
import {
  BATCH_DELIVERY_FEE,
  FOOD_GST_RATE,
  PLATFORM_FEE_DELIVERY,
  PLATFORM_FEE_TAKEAWAY,
  resolveOrderLineUnitPrice,
} from "@/lib/pricingEngine";

export interface BillBreakdownProps {
  order: Partial<Order> | null | undefined;
  className?: string;
}

export function BillBreakdown({ order, className = "" }: BillBreakdownProps) {
  const normFulfillment = String(
    (order as { fulfillment_mode?: string })?.fulfillment_mode ||
      order?.delivery_type ||
      "delivery"
  ).toLowerCase();
  const isTakeaway =
    normFulfillment === "takeaway" ||
    normFulfillment === "counter_takeaway" ||
    normFulfillment === "pickup";

  // Calculate subtotal dynamically using stored calibrated line-item prices (no double-markup)
  const calculatedSubtotal = Array.isArray(order?.items) && order.items.length > 0
    ? Number(
        order.items
          .reduce(
            (sum, item) =>
              sum +
              resolveOrderLineUnitPrice(
                item as { price?: number; unit_price?: number; base_price?: number; is_calibrated_price?: boolean }
              ) *
                Number(item.quantity || 1),
            0
          )
          .toFixed(2)
      )
    : Number(order?.items_subtotal || 0);

  const deliveryCharge = Number(
    order?.delivery_fee != null
      ? order.delivery_fee
      : isTakeaway
      ? 0.0
      : BATCH_DELIVERY_FEE
  );
  const platformFee = Number(
    order?.platform_fee != null
      ? order.platform_fee
      : isTakeaway
      ? PLATFORM_FEE_TAKEAWAY
      : PLATFORM_FEE_DELIVERY
  );
  const gst = Number(
    order?.gst != null
      ? order.gst
      : (calculatedSubtotal * FOOD_GST_RATE).toFixed(2)
  );
  const tip = Number(order?.tip_amount || 0);
  const discount = Number(order?.discount_amount || 0);
  const roundOff = Number((order as { round_off?: number })?.round_off || 0);

  const calculatedTotal = Number(
    Math.max(
      0,
      calculatedSubtotal + deliveryCharge + platformFee + gst + tip - discount + roundOff
    ).toFixed(2)
  );
  const totalAmount = Number(
    order?.total_amount != null
      ? order.total_amount
      : order?.total != null
      ? order.total
      : calculatedTotal
  );

  const isCash =
    order?.payment_method?.toLowerCase().includes("cash") ||
    order?.payment_method?.toUpperCase() === "COD";

  return (
    <section className={`rounded-3xl border border-stone-200/80 bg-white p-5 sm:p-6 shadow-sm font-sans ${className}`}>
      <div className="flex items-center justify-between mb-4">
        <h3 className="text-base font-bold text-stone-900">Bill Breakdown</h3>
        <span className="rounded-full bg-stone-100 px-3 py-1 text-xs font-bold text-stone-700 border border-stone-200">
          {isCash ? "💵 COD" : "💳 UPI"}
        </span>
      </div>

      <div className="space-y-2.5 text-xs text-stone-600">
        <div className="flex items-center justify-between">
          <span>Items Subtotal</span>
          <span className="font-semibold text-stone-900">₹{formatINR(calculatedSubtotal)}</span>
        </div>

        <div className="flex items-center justify-between">
          <span>Delivery Charge</span>
          <span className="font-semibold text-stone-900">
            {deliveryCharge === 0 ? "FREE" : `₹${formatINR(deliveryCharge)}`}
          </span>
        </div>

        <div className="flex items-center justify-between">
          <span>Platform Fee</span>
          <span className="font-semibold text-stone-900">₹{formatINR(platformFee)}</span>
        </div>

        <div className="flex items-center justify-between text-stone-500">
          <span>Food GST (5%)</span>
          <span className="font-medium text-stone-800">₹{formatINR(gst)}</span>
        </div>

        {tip > 0 && (
          <div className="flex items-center justify-between text-emerald-600 font-medium">
            <span>Courier Tip</span>
            <span>₹{formatINR(tip)}</span>
          </div>
        )}

        {discount > 0 && (
          <div className="flex items-center justify-between text-emerald-600 font-medium">
            <span>Discount</span>
            <span>-₹{formatINR(discount)}</span>
          </div>
        )}

        {roundOff !== 0 && (
          <div className="flex items-center justify-between text-stone-500">
            <span>Cash Round Off</span>
            <span className="font-medium text-stone-800">
              {roundOff > 0 ? `+₹${formatINR(roundOff)}` : `-₹${formatINR(Math.abs(roundOff))}`}
            </span>
          </div>
        )}

        <div className="pt-3 border-t border-stone-200 flex items-center justify-between text-stone-900">
          <div>
            <span className="text-sm font-bold">Total Paid</span>
            <p className="text-[10px] text-stone-400">Inclusive of all taxes & charges</p>
          </div>
          <span className="text-xl font-black text-orange-600">
            ₹{formatINR(totalAmount)}
          </span>
        </div>
      </div>
    </section>
  );
}

export default BillBreakdown;
