import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, renderHook, act } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { server } from "../mocks/server";
import { API_URL } from "@/services/apiConfig";
import { BillBreakdown } from "@/components/orders/BillBreakdown";
import { useDeliveryOrders } from "@/hooks/delivery/useDeliveryOrders";
import * as deliveryService from "@/services/deliveryService";
import PartnerVerificationHub from "@/components/admin/PartnerVerificationHub";

const url = (path: string) => `${API_URL}${path.startsWith("/") ? path : `/${path}`}`;

describe("Phase 2 Regression Suite", () => {
  beforeEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  describe("BillBreakdown", () => {
    it("renders calibrated unit prices, takeaway fees (₹0 delivery / ₹2 platform), GST 5%, and round_off without double-markup", () => {
      render(
        <BillBreakdown
          order={
            {
              _id: "ord-p2-1",
              fulfillment_mode: "takeaway",
              delivery_type: "COUNTER_TAKEAWAY",
              payment_method: "cod",
              items: [
                {
                  id: "pasta-1",
                  name: "Red Sauce Pasta",
                  base_price: 50,
                  price: 61,
                  unit_price: 61,
                  quantity: 1,
                  is_calibrated_price: true,
                },
              ],
              items_subtotal: 61,
              gst: 3.05,
              delivery_fee: 0,
              platform_fee: 2,
              round_off: -0.05,
              total_amount: 66,
            } as any
          }
        />
      );

      expect(screen.getAllByText(/61\.00/).length).toBeGreaterThanOrEqual(1);
      expect(screen.getByText(/Food GST \(5%\)/i)).toBeInTheDocument();
      expect(screen.getByText(/3\.05/)).toBeInTheDocument();
      expect(screen.getByText(/FREE/i)).toBeInTheDocument();
      expect(screen.getByText(/2\.00/)).toBeInTheDocument();
      expect(screen.getByText(/Cash Round Off/i)).toBeInTheDocument();
      expect(screen.getByText(/66\.00/)).toBeInTheDocument();
    });
  });

  describe("useDeliveryOrders collectionMode forwarding", () => {
    it("forwards 'cash' collectionMode into verifyDeliveryOTP", async () => {
      const verifySpy = vi
        .spyOn(deliveryService, "verifyDeliveryOTP")
        .mockResolvedValue({ success: true } as any);

      const { result } = renderHook(() => useDeliveryOrders());
      await waitFor(() => {
        expect(result.current.loading).toBe(false);
      });

      act(() => {
        result.current.setOtpOrderId("del-ord-1");
        result.current.setOtp("4321");
      });

      await act(async () => {
        await result.current.verifyOTP("cash");
      });

      expect(verifySpy).toHaveBeenCalledWith("del-ord-1", 4321, "cash");
    });
  });

  describe("deliveryService error propagation", () => {
    it("propagates 403 CIH lockout error on acceptDelivery instead of faking success", async () => {
      localStorage.setItem("deliveryToken", "test-rider-jwt");
      server.use(
        http.put(url("/orders/delivery/accept/:id"), () =>
          HttpResponse.json(
            { detail: "Cash-in-Hand limit of ₹500 exceeded." },
            { status: 403 }
          )
        )
      );

      await expect(
        deliveryService.acceptDelivery("ord-lock-1", {
          name: "Runner",
          phone: "9998887776",
          vehicle: "Bike",
        })
      ).rejects.toThrow(/500/);
    });

    it("propagates 400 error on verifyDeliveryOTP instead of returning success:true", async () => {
      localStorage.setItem("deliveryToken", "test-rider-jwt");
      server.use(
        http.put(url("/orders/verify-otp/:id"), () =>
          HttpResponse.json({ detail: "Incorrect OTP" }, { status: 400 })
        )
      );

      await expect(
        deliveryService.verifyDeliveryOTP("ord-bad-otp", 9999, "cash")
      ).rejects.toThrow(/Incorrect OTP/i);
    });
  });

  describe("PartnerVerificationHub protected KYC blob fetch", () => {
    it("rewrites legacy /uploads/kyc/ path to /api/uploads/kyc/ and fetches with admin Bearer token", async () => {
      localStorage.setItem("adminToken", "test-admin-jwt");
      const user = userEvent.setup();

      const createObjectUrlSpy = vi
        .spyOn(URL, "createObjectURL")
        .mockReturnValue("blob:http://localhost/kyc-preview-1");
      const revokeObjectUrlSpy = vi
        .spyOn(URL, "revokeObjectURL")
        .mockImplementation(() => {});

      let capturedAuthHeader: string | null = null;
      let capturedFetchPath = "";

      server.use(
        http.get(url("/admin/verifications/pending"), () =>
          HttpResponse.json({
            counts: { all: 1, canteens: 1, tiffins: 0, stalls: 0, students: 0, externals: 0 },
            items: [
              {
                id: "rest-kyc-1",
                partner_type: "restaurant",
                vendor_type: "CAMPUS_CANTEEN",
                business_name: "Zeal Test Kitchen",
                owner_name: "Owner Name",
                phone: "9876543210",
                email: "owner@zeal.edu",
                compliance_doc_url: "/uploads/kyc/legacy-fssai.png",
                compliance_doc_type: "FSSAI Certificate",
              },
            ],
          })
        ),
        http.get(url("/api/uploads/kyc/legacy-fssai.png"), ({ request }) => {
          capturedAuthHeader = request.headers.get("authorization");
          capturedFetchPath = new URL(request.url).pathname;
          return new HttpResponse(new Uint8Array([137, 80, 78, 71]), {
            status: 200,
            headers: { "Content-Type": "image/png" },
          });
        })
      );

      render(<PartnerVerificationHub />);

      await waitFor(() => {
        expect(screen.getByText("Zeal Test Kitchen")).toBeInTheDocument();
      });

      await user.click(screen.getByRole("button", { name: /Inspect KYC/i }));
      await user.click(screen.getByRole("button", { name: /^View$/i }));

      await waitFor(() => {
        expect(capturedFetchPath).toBe("/api/uploads/kyc/legacy-fssai.png");
      });
      expect(capturedAuthHeader).toBe("Bearer test-admin-jwt");
      expect(createObjectUrlSpy).toHaveBeenCalledTimes(1);

      await waitFor(() => {
        const img = screen.getByAltText("KYC Document Preview") as HTMLImageElement;
        expect(img.src).toBe("blob:http://localhost/kyc-preview-1");
      });

      expect(revokeObjectUrlSpy).not.toHaveBeenCalled();
    });
  });
});
