from typing import Any, Optional
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.campus_config import (
    CANTEEN_DEFAULT_LAT,
    CANTEEN_DEFAULT_LNG,
    build_geo_point,
    is_valid_lat_lng,
)


class GeoPoint(BaseModel):
    type: str = "Point"
    coordinates: list[float]

    @model_validator(mode="after")
    def validate_geojson(self) -> "GeoPoint":
        if self.type != "Point":
            raise ValueError("geo_point.type must be 'Point'")
        if len(self.coordinates) != 2:
            raise ValueError("geo_point.coordinates must be [longitude, latitude]")
        lng, lat = self.coordinates[0], self.coordinates[1]
        if not is_valid_lat_lng(lat, lng):
            raise ValueError("geo_point coordinates out of range (lng [-180,180], lat [-90,90])")
        self.coordinates = [float(lng), float(lat)]
        return self


class DeliveryAddressPayload(BaseModel):
    model_config = ConfigDict(extra="allow")

    building: Optional[str] = None
    room: Optional[str] = None
    landmark: Optional[str] = None
    instructions: Optional[str] = None
    geo_point: Optional[GeoPoint] = None


class OrderItem(BaseModel):
    id: str
    name: str
    price: float
    quantity: int
    is_budget_meal: bool = False


class Order(BaseModel):
    restaurant_email: str
    customer_name: str
    phone: str
    address: str

    # "cod" | "online"
    payment_method: str = Field(default="cod")

    # Independent of order lifecycle status.
    # COD stays pending; online moves through processing/paid/failed/etc.
    payment_status: str = Field(default="pending")

    total: float = 0.0
    total_amount: Optional[float] = None
    items_subtotal: Optional[float] = None
    gst: Optional[float] = None
    delivery_fee: Optional[float] = None
    platform_fee: Optional[float] = None
    commission_amount: Optional[float] = None
    net_payout: Optional[float] = None

    # Delivery recipient type
    delivery_for: str = "self"

    # Delivery Type: "HOSTEL_BATCH" | "STANDARD" | "EXPRESS_DOOR" | "COUNTER_TAKEAWAY"
    delivery_type: str = "HOSTEL_BATCH"
    # Modern fulfillment mode: "delivery" | "takeaway"
    fulfillment_mode: Optional[str] = None
    order_type: Optional[str] = None
    hostel_block: Optional[str] = None
    batch_window_id: Optional[str] = None
    scheduled_wave: Optional[str] = None
    batch_id: Optional[str] = None
    is_batch_addon: bool = False
    tip_amount: float = 0.0

    # Pricing breakdown (statutory GST, platform fee, commission, partner earning)
    pricing_breakdown: Optional[dict[str, Any]] = None

    # Coupon & Cash Round-off support
    coupon_code: Optional[str] = None
    discount_amount: Optional[float] = 0.0
    round_off: Optional[float] = 0.0

    # Customer GPS - optional
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    delivery_address: Optional[DeliveryAddressPayload] = None

    # Restaurant GPS
    restaurant_latitude: float = CANTEEN_DEFAULT_LAT
    restaurant_longitude: float = CANTEEN_DEFAULT_LNG

    @model_validator(mode="after")
    def validate_coordinates(self) -> "Order":
        if self.latitude is not None or self.longitude is not None:
            if self.latitude is None or self.longitude is None or not is_valid_lat_lng(self.latitude, self.longitude):
                raise ValueError("latitude must be in [-90, 90] and longitude in [-180, 180]")
            if self.delivery_address is None:
                self.delivery_address = DeliveryAddressPayload(
                    geo_point=GeoPoint(type="Point", coordinates=[float(self.longitude), float(self.latitude)])
                )
            elif self.delivery_address.geo_point is None:
                gp = build_geo_point(self.latitude, self.longitude)
                if gp:
                    self.delivery_address.geo_point = GeoPoint(**gp)
        return self

    status: str = "Pending"

    delivery_otp: Optional[int] = None

    otp_verified: bool = False

    review_submitted: bool = False

    items: list[OrderItem]

    restaurant: Optional["RestaurantSnapshot"] = None
    restaurant_info: Optional["RestaurantSnapshot"] = None
    restaurant_id: Optional[str] = None
    restaurant_name: Optional[str] = None


class RestaurantSnapshot(BaseModel):
    name: Optional[str] = "Zeal Campus Eatery"
    address: Optional[str] = "Zeal College Campus, Narhe"
    stall_location: Optional[str] = None
    phone: Optional[str] = None
    latitude: Optional[float] = CANTEEN_DEFAULT_LAT
    longitude: Optional[float] = CANTEEN_DEFAULT_LNG


class OrderResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="allow")

    id: Optional[str] = None
    _id: Optional[str] = None
    delivery_otp: Optional[str] = None
    restaurant_id: Optional[str] = None
    restaurant_name: Optional[str] = None
    restaurant: Optional[RestaurantSnapshot] = None
    restaurant_info: Optional[RestaurantSnapshot] = None
    items: list[Any] = Field(default_factory=list)
    timeline: list[Any] = Field(default_factory=list)
    status_history: list[Any] = Field(default_factory=list)
    items_subtotal: float = 0.0
    gst: float = 0.0
    delivery_fee: float = 0.0
    platform_fee: float = 0.0
    commission_amount: float = 0.0
    net_payout: float = 0.0
    total_amount: float = 0.0


# Aliases for flexible schema usage
OrderCreate = Order
OrderCreateRequest = Order


