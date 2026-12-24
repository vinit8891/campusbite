"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import DeliveryOrdersPage from "@/app/delivery/dashboard/orders/page";
import { AUTH_STORAGE_KEYS, getDeliveryPartnerSession, getTokenForRole } from "@/lib/authTokens";
import { API_URL } from "@/services/apiConfig";
import { ROUTES } from "@/lib/routes";
import { DeliveryAgreementModal } from "@/components/delivery/DeliveryAgreementModal";

export { CourierOrders } from "@/components/delivery/CourierOrders";
export { ActiveRuns } from "@/components/delivery/ActiveRuns";

export default function ProtectedDeliveryOrdersRoute() {
  const router = useRouter();
  const [authorized, setAuthorized] = useState(false);
  const [agreementChecked, setAgreementChecked] = useState(false);
  const [agreementSigned, setAgreementSigned] = useState<boolean>(true);
  const [runnerId, setRunnerId] = useState("");
  const [runnerName, setRunnerName] = useState("");
  const [runnerPhone, setRunnerPhone] = useState("");

  useEffect(() => {
    const token = localStorage.getItem(AUTH_STORAGE_KEYS.deliveryToken);
    if (!token) {
      router.replace(ROUTES.DELIVERY_LOGIN);
      return;
    }
    setAuthorized(true);

    const partner = getDeliveryPartnerSession();
    const id = partner?.id || partner?._id || partner?.phone || partner?.email || "";
    setRunnerId(id);
    setRunnerName(partner?.name || "");
    setRunnerPhone(partner?.phone || "");

    if (!id) {
      setAgreementSigned(false);
      setAgreementChecked(true);
      return;
    }

    let active = true;
    const bearer = getTokenForRole("delivery_partner");
    fetch(`${API_URL}/api/delivery/agreement/status/${encodeURIComponent(id)}`, {
      headers: bearer ? { Authorization: `Bearer ${bearer}` } : undefined,
      cache: "no-store",
    })
      .then(async (res) => {
        if (!res.ok) {
          throw new Error(`HTTP ${res.status}`);
        }
        return (await res.json()) as { agreement_signed?: boolean };
      })
      .then((data) => {
        if (active) {
          setAgreementSigned(data.agreement_signed === true);
          setAgreementChecked(true);
        }
      })
      .catch(() => {
        // Fail closed: require agreement modal / re-verification on auth or network errors
        if (active) {
          setAgreementSigned(false);
          setAgreementChecked(true);
        }
      });

    return () => {
      active = false;
    };
  }, [router]);

  if (!authorized) return null;

  const showModal = agreementChecked && !agreementSigned;

  return (
    <>
      <div className={showModal ? "filter blur-md pointer-events-none select-none" : ""}>
        <DeliveryOrdersPage />
      </div>
      <DeliveryAgreementModal
        isOpen={showModal}
        runnerId={runnerId}
        runnerName={runnerName}
        initialPhone={runnerPhone}
        onSuccess={() => setAgreementSigned(true)}
      />
    </>
  );
}
