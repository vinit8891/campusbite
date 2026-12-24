import React from "react";
import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { AdminPricingSafeguardsCard } from "@/components/admin/AdminPricingSafeguardsCard";

describe("AdminPricingSafeguardsCard Component", () => {
  it("renders all active pricing safeguards and policies", () => {
    render(<AdminPricingSafeguardsCard />);

    // Header
    expect(
      screen.getByText("Active Platform Pricing Safeguards")
    ).toBeInTheDocument();
    expect(screen.getByText("Live Enforced")).toBeInTheDocument();

    // Flat Campus Delivery Fee: ₹15.00 (no minimum cart blocker)
    expect(screen.getByText("Flat Campus Delivery Fee")).toBeInTheDocument();
    expect(screen.getByText("₹15.00")).toBeInTheDocument();
    expect(screen.getByText(/Counter Takeaway is ₹0.00/i)).toBeInTheDocument();

    // Platform Tech Fee: ₹3.00 / ₹2.00
    expect(screen.getByText("Platform Tech Fee")).toBeInTheDocument();
    expect(screen.getByText("₹3.00 / ₹2.00")).toBeInTheDocument();
    expect(screen.getByText("(GST: 5%)")).toBeInTheDocument();

    // Canteen Commission Rate: 18.0%
    expect(screen.getByText("Canteen Commission Rate")).toBeInTheDocument();
    expect(screen.getByText("18.0%")).toBeInTheDocument();
    expect(screen.getByText(/Standard 18.0% platform take rate/i)).toBeInTheDocument();

    // Rider Base Payout & CIH Limit: ₹20.00 / ₹14.00 & ₹500.00
    expect(screen.getByText("Rider Base Payout & CIH Limit")).toBeInTheDocument();
    expect(screen.getByText("₹20.00 / ₹14.00")).toBeInTheDocument();
    expect(screen.getByText("(CIH Ceiling: ₹500.00)")).toBeInTheDocument();
    expect(screen.getByText(/Hard Lockout Active/i)).toBeInTheDocument();
  });
});
