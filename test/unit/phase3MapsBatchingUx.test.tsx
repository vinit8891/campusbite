import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { server } from "../mocks/server";
import { API_URL } from "@/services/apiConfig";

const mockReplace = vi.fn();
let mockSearchParams = new URLSearchParams();
let mockPathname = "/";

vi.mock("next/navigation", () => ({
  useRouter: () => ({
    push: vi.fn(),
    replace: mockReplace,
    prefetch: vi.fn(),
    back: vi.fn(),
  }),
  useSearchParams: () => mockSearchParams,
  usePathname: () => mockPathname,
}));

vi.mock("@/context/AuthContext", () => ({
  useAuth: () => ({ isLoggedIn: true, user: { name: "Student", email: "s@zeal.edu" } }),
}));

import OrdersPage from "@/app/orders/page";
import { isRestrictedPath } from "@/components/orders/LiveOrderTrackerBar";
import { OrderCard } from "@/components/orders/OrderCard";
import { AdminRiderCihOversight } from "@/components/admin/AdminRiderCihOversight";

const url = (path: string) => `${API_URL}${path.startsWith("/") ? path : `/${path}`}`;

describe("Phase 3 Regression Suite", () => {
  beforeEach(() => {
    localStorage.clear();
    mockReplace.mockReset();
    mockSearchParams = new URLSearchParams();
    mockPathname = "/";
  });

  describe("Smart /orders & /my-orders routing", () => {
    it("redirects to /orders/:id when exactly 1 active order exists without ?show_history=true", async () => {
      localStorage.setItem("token", "cust-jwt");
      server.use(
        http.get(url("/orders/my"), () =>
          HttpResponse.json([
            { _id: "ord-active-1", status: "Preparing", restaurant_name: "Zeal Canteen", total: 82, items: [] },
            { _id: "ord-old-1", status: "Delivered", restaurant_name: "Zeal Canteen", total: 60, items: [] },
          ])
        )
      );

      render(<OrdersPage />);
      await waitFor(() => {
        expect(mockReplace).toHaveBeenCalledWith("/orders/ord-active-1");
      });
    });

    it("bypasses redirect when ?show_history=true is present", async () => {
      localStorage.setItem("token", "cust-jwt");
      mockSearchParams = new URLSearchParams("show_history=true");
      server.use(
        http.get(url("/orders/my"), () =>
          HttpResponse.json([
            { _id: "ord-active-1", status: "Preparing", restaurant_name: "Zeal Canteen", total: 82, items: [] },
          ])
        )
      );

      render(<OrdersPage />);
      await waitFor(() => {
        expect(screen.getByText(/Zeal Canteen/)).toBeInTheDocument();
      });
      expect(mockReplace).not.toHaveBeenCalled();
    });

    it("stays on list when 2+ active orders exist", async () => {
      localStorage.setItem("token", "cust-jwt");
      server.use(
        http.get(url("/orders/my"), () =>
          HttpResponse.json([
            { _id: "ord-a1", status: "Preparing", restaurant_name: "Canteen One", total: 82, items: [] },
            { _id: "ord-a2", status: "Out for Delivery", restaurant_name: "Canteen Two", total: 120, items: [] },
          ])
        )
      );

      render(<OrdersPage />);
      await waitFor(() => {
        expect(screen.getByText("Canteen One")).toBeInTheDocument();
        expect(screen.getByText("Canteen Two")).toBeInTheDocument();
      });
      expect(mockReplace).not.toHaveBeenCalled();
    });
  });

  describe("LiveOrderTrackerBar restricted routes", () => {
    it("hides tracker bar on /orders, /orders/[id], /my-orders, and /checkout", () => {
      expect(isRestrictedPath("/orders")).toBe(true);
      expect(isRestrictedPath("/orders/abc123")).toBe(true);
      expect(isRestrictedPath("/my-orders")).toBe(true);
      expect(isRestrictedPath("/checkout")).toBe(true);
      expect(isRestrictedPath("/")).toBe(false);
      expect(isRestrictedPath("/restaurants")).toBe(false);
    });
  });

  describe("OrderCard email privacy", () => {
    it("never renders raw restaurant_email to customers", () => {
      render(
        <OrderCard
          order={
            {
              _id: "ord-priv-1",
              status: "Delivered",
              restaurant_name: "Zeal Main Canteen",
              restaurant_email: "secret-owner@internal.edu",
              total: 82,
              items: [{ id: "1", name: "Pasta", price: 61, quantity: 1 }],
              created_at: new Date().toISOString(),
            } as any
          }
        />
      );

      expect(screen.getByText("Zeal Main Canteen")).toBeInTheDocument();
      expect(screen.queryByText(/secret-owner@internal\.edu/i)).not.toBeInTheDocument();
    });
  });

  describe("AdminRiderCihOversight pending UTR remittance approvals", () => {
    it("displays pending UTR remittance and approves via API", async () => {
      localStorage.setItem("adminToken", "admin-jwt");
      const user = userEvent.setup();
      let approveCalled = false;

      server.use(
        http.get(url("/admin/riders/reconciliation"), () =>
          HttpResponse.json({
            total_campus_cih: 600,
            total_wages_kept: 40,
            net_unremitted_dues: 560,
            locked_riders_count: 1,
            approaching_limit_count: 0,
            riders: [],
          })
        ),
        http.get(url("/admin/remittances"), () =>
          HttpResponse.json({
            total: 1,
            items: [
              {
                id: "remit-pending-1",
                rider_id: "rider-1",
                rider_name: "Ravi Runner",
                phone: "9998887776",
                amount: 300,
                utr_number: "432198765432",
                status: "PENDING_VERIFICATION",
              },
            ],
          })
        ),
        http.post(url("/admin/remittances/remit-pending-1/approve"), () => {
          approveCalled = true;
          return HttpResponse.json({
            success: true,
            id: "remit-pending-1",
            status: "APPROVED",
            amount: 300,
            utr_number: "432198765432",
            net_cash_due: 260,
            is_locked: false,
            message: "Approved!",
          });
        })
      );

      render(<AdminRiderCihOversight />);

      await waitFor(() => {
        expect(screen.getByText(/432198765432/)).toBeInTheDocument();
      });

      await user.click(screen.getByRole("button", { name: /Approve UTR/i }));
      await waitFor(() => {
        expect(approveCalled).toBe(true);
      });
    });
  });
});
