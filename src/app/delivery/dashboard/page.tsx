"use client";

import { useState, useEffect } from "react";
import Link from "next/link";
import { Package, Bike, ArrowRight, ShieldCheck, FileDown, CheckCircle2 } from "lucide-react";
import { Skeleton } from "@/components/ui/skeleton";
import { ROUTES } from "@/lib/routes";
import { useDeliveryDashboard } from "@/hooks/delivery/useDeliveryDashboard";
import { DeliveryDashboardHeader } from "@/components/delivery/DeliveryDashboardHeader";
import { DeliveryDashboardStatCards } from "@/components/delivery/DeliveryDashboardStatCards";
import { RecentAssignedOrdersSection } from "@/components/delivery/RecentAssignedOrdersSection";
import { RemitDuesModal } from "@/components/delivery/RemitDuesModal";
import { RunnerAgreementModal } from "@/components/delivery/RunnerAgreementModal";
import {
  getRiderCashReconciliation,
  MAX_UNREMITTED_CASH_LIMIT,
} from "@/services/deliveryPartnerService";
import { MessShiftRoster } from "@/components/delivery/MessShiftRoster";
import { RiderStreakMilestoneCard } from "@/components/delivery/RiderStreakMilestoneCard";
import { API_URL } from "@/services/apiConfig";
import { getTokenForRole } from "@/lib/authTokens";
import { toast } from "sonner";

function DashboardSkeleton() {
  return (
    <div className="space-y-6">
      <Skeleton className="h-32 w-full rounded-3xl" />
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4 lg:grid-cols-5">
        {Array.from({ length: 5 }).map((_, index) => (
          <Skeleton key={index} className="h-28 w-full rounded-2xl" />
        ))}
      </div>
      <Skeleton className="h-64 w-full rounded-3xl" />
    </div>
  );
}

export default function DeliveryDashboard() {
  const {
    partner,
    stats,
    loading,
    error,
    assigned,
    pickedUp,
    deliveredToday,
    earningsToday,
    totalDeliveries,
    recent,
  } = useDeliveryDashboard();

  const [activeTab, setActiveTab] = useState<"live" | "orders" | "roster">("live");
  const [isRemitModalOpen, setIsRemitModalOpen] = useState(false);
  const [localRecon, setLocalRecon] = useState(() =>
    partner?.phone ? getRiderCashReconciliation(partner.phone) : null
  );

  const [agreementSigned, setAgreementSigned] = useState<boolean>(false);
  const [agreementChecked, setAgreementChecked] = useState(false);

  const handleDownloadAgreementPdf = async () => {
    const token = getTokenForRole("delivery_partner");
    if (!token) {
      toast.error("Please log in again to download your agreement.");
      return;
    }
    try {
      const res = await fetch(
        `${API_URL}/api/delivery/agreement/download-pdf/${encodeURIComponent(effectiveRunnerId)}`,
        {
          headers: { Authorization: `Bearer ${token}` },
        }
      );
      if (!res.ok) {
        throw new Error(`Download failed (${res.status})`);
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `CampusBite_Runner_Agreement_${effectiveRunnerId}.pdf`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch {
      toast.error("Unable to download signed agreement PDF.");
    }
  };

  useEffect(() => {
    let active = true;
    async function checkAgreement() {
      const runnerId = partner?.id || partner?._id || partner?.phone || partner?.email;
      if (!runnerId) return;

      if (
        partner?.agreement_signed === true ||
        (stats as { agreement_signed?: boolean })?.agreement_signed === true
      ) {
        if (active) {
          setAgreementSigned(true);
          setAgreementChecked(true);
        }
        return;
      }

      if (partner?.agreement_signed === false) {
        if (active) {
          setAgreementSigned(false);
          setAgreementChecked(true);
        }
        return;
      }

      try {
        const queryParams = new URLSearchParams();
        if (partner?.phone) queryParams.set("phone", partner.phone);
        if (runnerId) queryParams.set("runner_id", runnerId);

        const token = getTokenForRole("delivery_partner");
        if (!token) {
          if (active) {
            setAgreementSigned(false);
            setAgreementChecked(true);
          }
          return;
        }

        const res = await fetch(
          `${API_URL}/api/delivery/agreement/status?${queryParams.toString()}`,
          {
            headers: { Authorization: `Bearer ${token}` },
            cache: "no-store",
          }
        );
        if (res.ok) {
          const data = await res.json();
          if (active) {
            setAgreementSigned(Boolean(data.agreement_signed));
            setAgreementChecked(true);
          }
        } else {
          // Fail closed on 401/403/5xx
          if (active) {
            setAgreementSigned(false);
            setAgreementChecked(true);
          }
        }
      } catch {
        // Fail closed on network error
        if (active) {
          setAgreementSigned(false);
          setAgreementChecked(true);
        }
      }
    }

    if (partner) {
      void checkAgreement();
    }
    return () => {
      active = false;
    };
  }, [partner, stats]);

  useEffect(() => {
    if (partner?.phone) {
      setLocalRecon(getRiderCashReconciliation(partner.phone));
    }
    const updateRecon = () => {
      if (partner?.phone) {
        setLocalRecon(getRiderCashReconciliation(partner.phone));
      }
    };
    window.addEventListener("delivery_state_changed", updateRecon);
    window.addEventListener("storage", updateRecon);
    return () => {
      window.removeEventListener("delivery_state_changed", updateRecon);
      window.removeEventListener("storage", updateRecon);
    };
  }, [partner?.phone]);

  if (loading) {
    return <DashboardSkeleton />;
  }

  const activeRunsCount = assigned + pickedUp;
  const primaryActiveOrder = recent.find(
    (o) => o.status === "Assigned" || o.status === "Out for Delivery"
  ) || recent[0];

  const netCashDue =
    stats.cash_reconciliation?.net_cash_due ??
    localRecon?.net_cash_due ??
    (stats.net_cash_due ?? 0);

  const cashInHand =
    localRecon?.cash_in_hand ??
    partner?.cash_in_hand ??
    stats?.cash_in_hand ??
    netCashDue;

  const isLocked =
    stats.cash_reconciliation?.isLocked ||
    stats.isLocked ||
    localRecon?.isLocked ||
    netCashDue >= MAX_UNREMITTED_CASH_LIMIT;

  const isUnverified =
    partner?.verification_status === "pending" ||
    partner?.verification_status === "PENDING_VERIFICATION" ||
    partner?.is_verified === false ||
    stats.verification_status === "pending" ||
    stats.verification_status === "PENDING_VERIFICATION" ||
    stats.is_verified === false;

  const showAgreementModal = agreementChecked && !agreementSigned;
  const effectiveRunnerId =
    partner?.id || partner?._id || partner?.phone || partner?.email || "runner-partner";

  return (
    <div className="relative min-h-screen">
      <div
        className={`space-y-6 sm:space-y-8 transition-all duration-300 ${
          showAgreementModal ? "filter blur-md pointer-events-none select-none" : ""
        }`}
      >
      {/* ⏳ Courier Application Under Review Banner */}
      {isUnverified ? (
        <div className="rounded-2xl sm:rounded-3xl bg-amber-500/10 border-2 border-amber-400/80 p-5 sm:p-6 text-stone-900 shadow-sm">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
            <div className="flex items-start gap-3.5">
              <div className="p-2.5 rounded-2xl bg-amber-100 text-amber-900 shrink-0 text-2xl font-black">
                ⏳
              </div>
              <div className="space-y-1">
                <div className="flex items-center gap-2">
                  <h2 className="text-base sm:text-lg font-black text-amber-950">
                    Application Under Review
                  </h2>
                  <span className="rounded-full bg-amber-200/90 border border-amber-300 px-2.5 py-0.5 text-[11px] font-black text-amber-900 uppercase tracking-wide">
                    KYC Approval Pending
                  </span>
                </div>
                <p className="text-xs sm:text-sm text-stone-700 font-medium leading-relaxed max-w-2xl">
                  Your delivery partner profile and verification documents are currently being reviewed by platform administrators. You cannot toggle On-Duty or accept live delivery runs until your account is approved.
                </p>
              </div>
            </div>
            <div className="flex items-center gap-2 shrink-0">
              <span className="text-xs font-bold text-amber-800 bg-amber-100/90 px-3.5 py-2 rounded-xl border border-amber-300">
                Awaiting Admin Verification
              </span>
            </div>
          </div>
        </div>
      ) : null}

      {/* ⚠️ Courier Cash-in-Hand (CIH) Hard Lockout Crimson Alert Banner */}
      {isLocked ? (
        <div className="rounded-2xl sm:rounded-3xl bg-rose-600 border border-rose-500 text-white p-5 sm:p-6 shadow-lg">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
            <div className="flex items-start gap-3.5">
              <div className="p-2.5 rounded-2xl bg-white/20 shrink-0 text-2xl">
                ⚠️
              </div>
              <div className="space-y-1">
                <h2 className="text-base sm:text-lg font-black tracking-tight text-white flex items-center gap-2">
                  <span>Order Claiming Paused</span>
                  <span className="text-[11px] font-extrabold uppercase tracking-wider bg-white/25 px-2 py-0.5 rounded-full">
                    CIH Hard Lockout
                  </span>
                </h2>
                <p className="text-xs sm:text-sm text-rose-100 font-medium leading-relaxed max-w-2xl">
                  You are holding ₹{netCashDue.toFixed(2)} in physical cash (limit ₹500.00). Scan the UPI QR code to remit your dues and resume deliveries immediately.
                </p>
              </div>
            </div>
            <button
              type="button"
              onClick={() => setIsRemitModalOpen(true)}
              className="w-full sm:w-auto inline-flex items-center justify-center gap-2 rounded-xl bg-white px-5 py-3 text-sm font-black text-rose-700 shadow-md transition hover:bg-rose-50 active:scale-98 cursor-pointer shrink-0"
            >
              <span>💸 Remit Dues Now (UPI QR)</span>
            </button>
          </div>
        </div>
      ) : null}
      {/* ⚡ Active Delivery Alert Banner */}
      {activeRunsCount > 0 ? (
        <div className="relative overflow-hidden rounded-2xl sm:rounded-3xl bg-gradient-to-r from-amber-600 via-orange-600 to-orange-700 text-white p-5 sm:p-6 shadow-md border border-orange-400/40">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <span className="flex h-3 w-3 relative">
                <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-amber-200 opacity-75" />
                <span className="relative inline-flex rounded-full h-3 w-3 bg-white" />
              </span>
              <span className="text-xs sm:text-sm font-black tracking-wider uppercase bg-white/20 px-2.5 py-0.5 rounded-full backdrop-blur-xs">
                ⚡ ACTIVE DELIVERY IN PROGRESS
              </span>
            </div>

            <span className="text-xs font-bold bg-amber-950/40 px-2.5 py-1 rounded-lg border border-white/20">
              {activeRunsCount} Active Run{activeRunsCount > 1 ? "s" : ""}
            </span>
          </div>

          <div className="mt-3.5 space-y-1">
            <h2 className="text-lg sm:text-xl font-black">
              Dropoff: {primaryActiveOrder?.address || "Campus Hostel Dropoff"}
            </h2>
            <p className="text-xs sm:text-sm text-orange-100 font-medium">
              Customer: {primaryActiveOrder?.customer_name || "Student"} • {primaryActiveOrder?.phone || "Contact available"}
            </p>
          </div>

          <div className="mt-4 pt-4 border-t border-white/20 flex flex-col sm:flex-row gap-2.5 sm:items-center sm:justify-between">
            <p className="text-xs text-orange-100 hidden sm:block">
              Collect 4-digit OTP handover code from recipient upon delivery.
            </p>

            <Link
              href={ROUTES.DELIVERY_ORDERS}
              className="w-full sm:w-auto inline-flex items-center justify-center gap-2 rounded-xl bg-white px-5 py-3 text-sm font-bold text-orange-700 shadow-sm transition hover:bg-orange-50 active:scale-98"
            >
              <ShieldCheck className="h-4 w-4" />
              Continue Delivery & Verify OTP 🔐
            </Link>
          </div>
        </div>
      ) : null}

      {/* Warm Greeting Header */}
      <DeliveryDashboardHeader partner={partner} error={error} />

      {/* 📜 Legal MoU & Signed Agreement Download Card */}
      {agreementSigned && (
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 p-4 sm:p-5 rounded-2xl bg-white border border-stone-200/80 shadow-xs">
          <div className="flex items-center gap-3">
            <div className="p-2.5 rounded-xl bg-emerald-50 text-emerald-600 shrink-0">
              <ShieldCheck className="w-5 h-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <span className="text-xs font-bold text-stone-900">
                  Campus Runner Engagement MoU
                </span>
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-emerald-100 text-[10px] font-extrabold text-emerald-800">
                  <CheckCircle2 className="w-3 h-3" />
                  <span>IT Act Sec 10A Executed</span>
                </span>
              </div>
              <p className="text-[11px] text-stone-500 mt-0.5">
                Work-study terms, gate drop safety mandate, and verified bi-weekly earnings ledger.
              </p>
            </div>
          </div>

          <button
            type="button"
            id="download-runner-signed-agreement-btn"
            onClick={handleDownloadAgreementPdf}
            className="inline-flex items-center justify-center gap-2 px-4 py-2.5 min-h-[44px] rounded-xl bg-orange-50 hover:bg-orange-100 text-orange-700 hover:text-orange-800 text-xs font-extrabold border border-orange-200/80 shadow-xs transition-all active:scale-98 cursor-pointer shrink-0"
          >
            <FileDown className="w-4 h-4 text-orange-600" />
            <span>Download Signed Agreement (PDF)</span>
          </button>
        </div>
      )}

      {/* Glanceable 2-Column Mobile Metrics Grid */}
      <DeliveryDashboardStatCards
        assigned={assigned}
        pickedUp={pickedUp}
        deliveredToday={deliveredToday}
        earningsToday={earningsToday}
        totalDeliveries={totalDeliveries}
        allTimeEarnings={stats.earnings}
        rating={stats.rating || 4.9}
      />

      {/* 🚀 Courier Shift Drops Milestones & Loss-Proof Bonus Rewards */}
      <RiderStreakMilestoneCard
        completedCount={deliveredToday || stats.completed || 0}
      />

      {/* Navigation Tabs */}
      <div className="w-full my-3">
        <div className="grid grid-cols-2 gap-2 p-1 bg-zinc-100/80 rounded-2xl border border-zinc-200/70">
          <button
            type="button"
            onClick={() => setActiveTab('live')}
            className={`flex items-center justify-center gap-1.5 py-2.5 px-3 rounded-xl text-xs font-bold transition-all ${
              activeTab === 'live' || activeTab === 'orders'
                ? 'bg-white text-orange-600 shadow-sm border border-zinc-200/50'
                : 'text-zinc-600 hover:text-zinc-900'
            }`}
          >
            <span>⚡</span>
            <span>Live Orders & Dispatch</span>
          </button>

          <button
            type="button"
            onClick={() => setActiveTab('roster')}
            className={`flex items-center justify-center gap-1.5 py-2.5 px-3 rounded-xl text-xs font-bold transition-all ${
              activeTab === 'roster'
                ? 'bg-white text-orange-600 shadow-sm border border-zinc-200/50'
                : 'text-zinc-600 hover:text-zinc-900'
            }`}
          >
            <span>📅</span>
            <span>Mess Shift Roster</span>
          </button>
        </div>
      </div>

      {activeTab === "roster" ? (
        <MessShiftRoster
          courierPhone={partner?.phone}
          isOnline={partner?.is_active}
        />
      ) : (
        <>
          {/* Quick Runner Action Tiles */}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Link
              href={ROUTES.DELIVERY_AVAILABLE}
              className="group flex items-center justify-between rounded-2xl border border-stone-200/80 bg-white p-4 sm:p-5 shadow-xs transition hover:border-orange-300 hover:shadow-sm"
            >
              <div className="flex items-center gap-3">
                <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-orange-50 text-orange-600 group-hover:bg-orange-600 group-hover:text-white transition-colors">
                  <Package className="h-5 w-5" />
                </div>
                <div>
                  <h3 className="text-sm sm:text-base font-bold text-stone-900">
                    Available Orders & Batch Drops
                  </h3>
                  <p className="text-xs text-stone-500">
                    Claim single or bundled hostel deliveries (₹20 base + ₹14/batch add-on)
                  </p>
                </div>
              </div>
              <ArrowRight className="h-5 w-5 text-stone-400 group-hover:text-orange-600 transition-colors" />
            </Link>

            <Link
              href={ROUTES.DELIVERY_ORDERS}
              className="group flex items-center justify-between rounded-2xl border border-stone-200/80 bg-white p-4 sm:p-5 shadow-xs transition hover:border-orange-300 hover:shadow-sm"
            >
              <div className="flex items-center gap-3">
                <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-amber-50 text-amber-600 group-hover:bg-amber-600 group-hover:text-white transition-colors">
                  <Bike className="h-5 w-5" />
                </div>
                <div>
                  <h3 className="text-sm sm:text-base font-bold text-stone-900">
                    My Active Runs & Manifest
                  </h3>
                  <p className="text-xs text-stone-500">
                    Canteen checklist, GPS navigation, and OTP handover
                  </p>
                </div>
              </div>
              <ArrowRight className="h-5 w-5 text-stone-400 group-hover:text-amber-600 transition-colors" />
            </Link>
          </div>

          {/* Recent Assigned Orders Section */}
          <RecentAssignedOrdersSection recent={recent} />

          {/* History & Payouts Link Card */}
          <Link
            href={ROUTES.DELIVERY_HISTORY}
            className="block rounded-2xl sm:rounded-3xl border border-stone-200/80 bg-white p-5 sm:p-6 shadow-xs transition hover:border-orange-300 hover:shadow-sm"
          >
            <div className="flex items-center justify-between">
              <div>
                <h2 className="text-lg sm:text-xl font-bold text-stone-900">
                  📜 Delivery & Payout History
                </h2>
                <p className="mt-1 text-xs sm:text-sm text-stone-500">
                  View all completed campus runs, tip breakdowns, and weekly courier earnings.
                </p>
              </div>
              <ArrowRight className="h-5 w-5 text-stone-400" />
            </div>
          </Link>
        </>
      )}

      <RemitDuesModal
        isOpen={isRemitModalOpen}
        onClose={() => setIsRemitModalOpen(false)}
        courier={partner}
        duesAmount={cashInHand || netCashDue}
        phone={partner?.phone}
        onRemitSuccess={() => {
          if (partner?.phone) {
            setLocalRecon(getRiderCashReconciliation(partner.phone));
          }
        }}
      />
      </div>

      {showAgreementModal && (
        <RunnerAgreementModal
          isOpen={showAgreementModal}
          runnerId={effectiveRunnerId}
          initialFullName={partner?.full_name || partner?.name || ""}
          initialPhone={partner?.phone || ""}
          initialCollegeId={partner?.college_id || ""}
          initialUpiId={partner?.payout_upi_id || partner?.upi_id || ""}
          initialHostelBlock={partner?.hostel_block || ""}
          initialEmergencyContact={partner?.emergency_contact || ""}
          onSuccess={() => {
            setAgreementSigned(true);
          }}
        />
      )}
    </div>
  );
}
