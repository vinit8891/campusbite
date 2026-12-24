"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import RestaurantSettlementsPage from "@/components/restaurant/RestaurantSettlementsPage";
import { PartnerAgreementModal } from "@/components/partner/PartnerAgreementModal";
import { usePartnerAgreementGuard } from "@/hooks/partner/usePartnerAgreementGuard";
import { AUTH_STORAGE_KEYS, getRestaurantOwnerEmail } from "@/lib/authTokens";
import { ROUTES } from "@/lib/routes";

export default function ProtectedRestaurantSettlementsRoute() {
  const router = useRouter();
  const [authorized, setAuthorized] = useState(false);

  const {
    showModal,
    canteenId,
    canteenName,
    initialFssai,
    initialPhone,
    initialSignatory,
    handleAgreementSuccess,
  } = usePartnerAgreementGuard();

  useEffect(() => {
    const token = localStorage.getItem(AUTH_STORAGE_KEYS.restaurantToken);
    if (!token) {
      router.replace(ROUTES.RESTAURANT_LOGIN);
      return;
    }
    setAuthorized(true);
  }, [router]);

  if (!authorized) return null;

  return (
    <>
      <div className={showModal ? "filter blur-md pointer-events-none select-none" : ""}>
        <RestaurantSettlementsPage />
      </div>
      <PartnerAgreementModal
        isOpen={showModal}
        canteenId={canteenId || getRestaurantOwnerEmail() || ""}
        canteenName={canteenName}
        initialFssai={initialFssai}
        initialPhone={initialPhone}
        initialSignatory={initialSignatory}
        onSuccess={handleAgreementSuccess}
      />
    </>
  );
}
