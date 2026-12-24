"use client";

import { useEffect } from "react";
import { useCheckout } from "@/context/CheckoutContext";
import { CANTEEN_DEFAULT_LAT, CANTEEN_DEFAULT_LNG } from "@/lib/campusConfig";

type Props = {
  restaurantEmail: string;
  latitude?: number | null;
  longitude?: number | null;
};

export default function RestaurantCheckoutSetup({
  restaurantEmail,
  latitude,
  longitude,
}: Props) {
  const { setCheckout } = useCheckout();

  useEffect(() => {
    setCheckout((prev) => ({
      ...prev,

      restaurant_email: restaurantEmail,

      restaurant_latitude:
        latitude ?? prev.restaurant_latitude ?? CANTEEN_DEFAULT_LAT,

      restaurant_longitude:
        longitude ?? prev.restaurant_longitude ?? CANTEEN_DEFAULT_LNG,
    }));
  }, [
    restaurantEmail,
    latitude,
    longitude,
    setCheckout,
  ]);

  return null;
}