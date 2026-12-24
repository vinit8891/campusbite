import React from "react";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen } from "@testing-library/react";

const capturedMarkers: Array<{ title?: string; position?: { lat: number; lng: number } }> = [];

vi.mock("@react-google-maps/api", () => ({
  useJsApiLoader: () => ({ isLoaded: true, loadError: undefined }),
  GoogleMap: ({ children }: { children?: React.ReactNode }) => (
    <div data-testid="mock-google-map">{children}</div>
  ),
  PolylineF: () => <div data-testid="mock-polyline" />,
  MarkerF: ({ title, position }: { title?: string; position?: { lat: number; lng: number } }) => {
    capturedMarkers.push({ title, position });
    return (
      <div
        data-testid={`marker-${title || "unnamed"}`}
        data-lat={position?.lat}
        data-lng={position?.lng}
      />
    );
  },
}));

import { OrderTrackingMap } from "@/components/orders/OrderTrackingMap";

describe("OrderTrackingMap Phase 3b real coordinate verification", () => {
  const originalKey = process.env.NEXT_PUBLIC_GOOGLE_MAPS_API_KEY;

  beforeEach(() => {
    capturedMarkers.length = 0;
    process.env.NEXT_PUBLIC_GOOGLE_MAPS_API_KEY = "test-maps-key";
  });

  afterEach(() => {
    if (originalKey === undefined) {
      delete process.env.NEXT_PUBLIC_GOOGLE_MAPS_API_KEY;
    } else {
      process.env.NEXT_PUBLIC_GOOGLE_MAPS_API_KEY = originalKey;
    }
  });

  it("plots pickup marker strictly at custom saved restaurant coordinates (18.4551, 73.8319)", () => {
    render(
      <OrderTrackingMap
        order={
          {
            _id: "ord-custom-pin",
            status: "Out for Delivery",
            restaurant_name: "Real Partner Kitchen",
            restaurant_latitude: 18.4551,
            restaurant_longitude: 73.8319,
            latitude: 18.4491,
            longitude: 73.8272,
            address: "Boys Hostel 2 Gate",
          } as any
        }
      />
    );

    const pickup = screen.getByTestId("marker-Real Partner Kitchen");
    expect(pickup.getAttribute("data-lat")).toBe("18.4551");
    expect(pickup.getAttribute("data-lng")).toBe("73.8319");
    expect(screen.queryByTestId("missing-pickup-pin-notice")).not.toBeInTheDocument();
    expect(screen.queryByText(/Zeal Main Canteen/i)).not.toBeInTheDocument();
  });

  it("shows 'Pickup pin not configured', skips fake pickup marker, never renders 'Zeal Main Canteen', and keeps customer pin", () => {
    render(
      <OrderTrackingMap
        order={
          {
            _id: "ord-no-pin",
            status: "Preparing",
            restaurant_name: "No-Pin Eatery",
            restaurant_latitude: null,
            restaurant_longitude: null,
            restaurant: { latitude: null, longitude: null },
            latitude: 18.4491,
            longitude: 73.8272,
            address: "Boys Hostel 2 Gate",
          } as any
        }
      />
    );

    expect(screen.getByTestId("missing-pickup-pin-notice")).toHaveTextContent(
      /Pickup pin not configured/i
    );
    expect(screen.queryByTestId("marker-No-Pin Eatery")).not.toBeInTheDocument();
    expect(screen.queryByText(/Zeal Main Canteen/i)).not.toBeInTheDocument();

    const drop = screen.getByTestId("marker-Boys Hostel 2 Gate");
    expect(drop.getAttribute("data-lat")).toBe("18.4491");
    expect(drop.getAttribute("data-lng")).toBe("73.8272");
  });
});
