"use client";

import React from "react";
import { Award, Sparkles, CheckCircle2, TrendingUp, Flame, Gift } from "lucide-react";
import {
  RIDER_MILESTONES,
  MILESTONE_TIER_1,
  MILESTONE_TIER_2,
  MILESTONE_TIER_3,
} from "@/lib/orderPricing";
import { getTokenForRole } from "@/lib/authTokens";
import { authJson } from "@/services/authFetch";

interface TodayMilestonesResponse {
  success?: boolean;
  completed_today?: number;
  drops_completed?: number;
  bonus_earned?: number;
  unlocked_tier?: string | null;
  time_left?: string;
}

export interface RiderStreakMilestoneCardProps {
  completedCount?: number;
  onReset?: () => void;
}

export function RiderStreakMilestoneCard({
  completedCount: initialCount,
  onReset,
}: RiderStreakMilestoneCardProps) {
  const hasExplicitCount = typeof initialCount === "number";
  const [isMounted, setIsMounted] = React.useState(false);
  const [timeLeft, setTimeLeft] = React.useState("");
  const [effectiveCount, setEffectiveCount] = React.useState<number>(
    hasExplicitCount ? initialCount : 0
  );
  const [loading, setLoading] = React.useState<boolean>(!hasExplicitCount);
  const [fetchError, setFetchError] = React.useState<string | null>(null);
  const [apiBonusEarned, setApiBonusEarned] = React.useState<number | null>(null);

  React.useEffect(() => {
    setIsMounted(true);
  }, []);

  React.useEffect(() => {
    if (hasExplicitCount) {
      setEffectiveCount(initialCount);
      setLoading(false);
    }
  }, [hasExplicitCount, initialCount]);

  React.useEffect(() => {
    const token = getTokenForRole("delivery_partner");
    if (!token) {
      if (!hasExplicitCount) {
        setLoading(false);
        setFetchError("Sign in to view today's live milestone progress.");
      }
      return;
    }

    let cancelled = false;
    const fetchMilestones = async () => {
      try {
        if (!hasExplicitCount) setLoading(true);
        const data = await authJson<TodayMilestonesResponse>(
          "/courier/milestones/today",
          { role: "delivery_partner" }
        );
        if (cancelled) return;
        const serverCount =
          typeof data?.completed_today === "number"
            ? data.completed_today
            : typeof data?.drops_completed === "number"
              ? data.drops_completed
              : null;
        if (serverCount !== null) {
          setEffectiveCount(serverCount);
        }
        if (typeof data?.bonus_earned === "number") {
          setApiBonusEarned(data.bonus_earned);
        }
        if (typeof data?.time_left === "string" && data.time_left) {
          setTimeLeft(data.time_left);
        }
        setFetchError(null);
      } catch (err) {
        if (cancelled) return;
        if (!hasExplicitCount) {
          setFetchError(
            err instanceof Error
              ? err.message
              : "Could not load today's milestone progress."
          );
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    };

    void fetchMilestones();
    return () => {
      cancelled = true;
    };
  }, [hasExplicitCount]);

  React.useEffect(() => {
    const calculateTimeRemaining = () => {
      // Precise Asia/Kolkata (IST) day calculation
      const now = new Date();
      const utcTime = now.getTime() + now.getTimezoneOffset() * 60000;
      const istNow = new Date(utcTime + 5.5 * 3600000);

      const istEndOfDay = new Date(istNow);
      istEndOfDay.setHours(23, 59, 59, 999);

      const diffMs = istEndOfDay.getTime() - istNow.getTime();
      if (diffMs <= 1000) {
        setEffectiveCount(0);
        if (onReset) onReset();
        if (typeof window !== "undefined") {
          window.dispatchEvent(new Event("milestone_daily_reset"));
        }
        return "0h 0m left";
      }

      const hours = Math.floor(diffMs / (1000 * 60 * 60));
      const minutes = Math.floor((diffMs % (1000 * 60 * 60)) / (1000 * 60));
      if (hours === 0 && minutes === 0) {
        setEffectiveCount(0);
        if (onReset) onReset();
        if (typeof window !== "undefined") {
          window.dispatchEvent(new Event("milestone_daily_reset"));
        }
        return "0h 0m left";
      }

      return `${hours}h ${minutes}m left`;
    };

    const res = calculateTimeRemaining();
    setTimeLeft(res);
    const timer = setInterval(() => {
      const remaining = calculateTimeRemaining();
      setTimeLeft(remaining);
      if (remaining === "0h 0m left") {
        setEffectiveCount(0);
        if (onReset) onReset();
      }
    }, 10000);
    return () => clearInterval(timer);
  }, [onReset]);

  // Use effectiveCount (resets to 0 at 0h 0m left)
  const completedCount = effectiveCount;

  // Calculate current bonus unlocked
  let currentBonusEarned = apiBonusEarned ?? 0;
  if (apiBonusEarned === null) {
    if (completedCount >= MILESTONE_TIER_3.count) {
      currentBonusEarned = MILESTONE_TIER_3.bonus;
    } else if (completedCount >= MILESTONE_TIER_2.count) {
      currentBonusEarned = MILESTONE_TIER_2.bonus;
    } else if (completedCount >= MILESTONE_TIER_1.count) {
      currentBonusEarned = MILESTONE_TIER_1.bonus;
    }
  }

  // Next milestone calculation
  const nextMilestone =
    RIDER_MILESTONES.find((m) => completedCount < m.count) || null;
  const dropsNeeded = nextMilestone ? nextMilestone.count - completedCount : 0;

  if (!isMounted || loading) {
    return (
      <div
        data-testid="rider-streak-milestone-card"
        className="w-full rounded-2xl sm:rounded-3xl border border-amber-200/90 bg-gradient-to-br from-amber-500/10 via-orange-500/5 to-white p-5 sm:p-6 shadow-xs animate-pulse"
      >
        <div className="h-6 w-48 bg-amber-100/70 rounded mb-2" />
        <div className="h-4 w-72 bg-amber-50 rounded" />
      </div>
    );
  }

  if (fetchError && !hasExplicitCount) {
    return (
      <div
        data-testid="rider-streak-milestone-card"
        className="w-full rounded-2xl sm:rounded-3xl border border-amber-200/90 bg-amber-50/50 p-5 sm:p-6 shadow-xs"
      >
        <h2 className="text-sm font-black text-stone-900">
          Daily Milestones Unavailable
        </h2>
        <p className="mt-1 text-xs text-stone-600">{fetchError}</p>
      </div>
    );
  }

  return (
    <div
      data-testid="rider-streak-milestone-card"
      className="w-full rounded-2xl sm:rounded-3xl border border-amber-200/90 bg-gradient-to-br from-amber-500/10 via-orange-500/5 to-white p-5 sm:p-6 shadow-xs"
    >
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-amber-200/60 pb-4">
        <div className="space-y-1">
          <div className="flex items-center justify-between sm:justify-start gap-2 flex-wrap">
            <span className="inline-flex items-center gap-1.5 rounded-full bg-orange-500/10 px-2.5 py-1 text-[11px] font-bold text-orange-600 border border-orange-500/20">
              🔥 DAILY MILESTONES
            </span>
            <span
              suppressHydrationWarning
              className="inline-flex items-center gap-1 text-[11px] font-bold text-zinc-500 bg-zinc-100 px-2 py-0.5 rounded-full"
            >
              ⏰ {timeLeft || "Calculating..."}
            </span>
            {currentBonusEarned > 0 && (
              <span
                suppressHydrationWarning
                className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2.5 py-0.5 text-[11px] font-extrabold text-emerald-800"
              >
                <Sparkles className="h-3 w-3 text-emerald-600" />
                Unlocked +₹{currentBonusEarned} Bonus
              </span>
            )}
          </div>
          <h2 className="text-lg sm:text-xl font-black text-stone-900 tracking-tight">
            Complete Daily Drops, Unlock Guaranteed Cash
          </h2>
          <p className="text-xs text-stone-600">
            Resets daily at 11:59 PM • Completed runs count towards today&apos;s payout
          </p>
        </div>

        {nextMilestone ? (
          <div className="rounded-2xl bg-white border border-orange-200 px-4 py-2 text-right shadow-xs">
            <span className="block text-[10px] font-extrabold uppercase tracking-wider text-stone-500">
              Next Reward Tier
            </span>
            <span
              suppressHydrationWarning
              className="text-sm sm:text-base font-black text-orange-600"
            >
              {dropsNeeded} more drop{dropsNeeded > 1 ? "s" : ""} for +₹{nextMilestone.bonus}
            </span>
          </div>
        ) : (
          <div className="rounded-2xl bg-emerald-100 border border-emerald-300 px-4 py-2 text-right shadow-xs">
            <span className="block text-[10px] font-extrabold uppercase tracking-wider text-emerald-800">
              Maximum Milestone Reached
            </span>
            <span
              suppressHydrationWarning
              className="text-sm sm:text-base font-black text-emerald-900"
            >
              🎉 +₹100 Max Tier Unlocked!
            </span>
          </div>
        )}
      </div>

      {/* 3 Milestone Tier Progress Tiles */}
      <div className="mt-4 grid grid-cols-1 sm:grid-cols-3 gap-3">
        {RIDER_MILESTONES.map((tier, index) => {
          const isUnlocked = completedCount >= tier.count;
          const progressPercent = Math.min(
            100,
            Math.round((completedCount / tier.count) * 100)
          );

          return (
            <div
              key={tier.count}
              className={`rounded-2xl border p-4 transition-all ${
                isUnlocked
                  ? "border-emerald-300 bg-emerald-50/70 shadow-xs"
                  : "border-stone-200/80 bg-white"
              }`}
            >
              <div className="flex items-center justify-between">
                <span className="text-xs font-black uppercase tracking-wide text-stone-700 flex items-center gap-1.5">
                  <Award
                    className={`h-4 w-4 ${
                      isUnlocked ? "text-emerald-600" : "text-amber-500"
                    }`}
                  />
                  <span>Tier {index + 1}</span>
                </span>
                <span
                  suppressHydrationWarning
                  className={`text-xs font-black px-2 py-0.5 rounded-full ${
                    isUnlocked
                      ? "bg-emerald-600 text-white"
                      : "bg-amber-100 text-amber-900 border border-amber-300"
                  }`}
                >
                  +₹{tier.bonus} Bonus
                </span>
              </div>

              <div className="mt-2.5 space-y-1">
                <div className="flex justify-between text-xs font-bold text-stone-900">
                  <span>{tier.count} Completed Drops</span>
                  <span
                    suppressHydrationWarning
                    className={isUnlocked ? "text-emerald-700" : "text-stone-500"}
                  >
                    {isUnlocked ? "Unlocked ✅" : `${completedCount}/${tier.count}`}
                  </span>
                </div>

                {/* Progress Bar */}
                <div
                  suppressHydrationWarning
                  className="h-2 w-full rounded-full bg-stone-100 overflow-hidden"
                >
                  <div
                    suppressHydrationWarning
                    className={`h-full transition-all rounded-full ${
                      isUnlocked ? "bg-emerald-500" : "bg-orange-500"
                    }`}
                    style={{ width: `${progressPercent}%` }}
                  />
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

export const CourierMilestones = RiderStreakMilestoneCard;
export default RiderStreakMilestoneCard;
