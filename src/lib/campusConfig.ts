/**
 * Canonical Zeal Narhe Campus coordinate configuration (single source of truth).
 *
 * NOTE: Confirm the exact Google Maps pin for Zeal Main Canteen and each hostel
 * gate on-site before production launch and update these values here only.
 */

export const CAMPUS_NAME = "Zeal College Campus, Narhe, Pune";

export const CAMPUS_DEFAULT_LAT = 18.4485;
export const CAMPUS_DEFAULT_LNG = 73.8267;

export const CANTEEN_DEFAULT_LAT = 18.4485;
export const CANTEEN_DEFAULT_LNG = 73.8267;

export const CAMPUS_DROP_DEFAULT_LAT = 18.4482;
export const CAMPUS_DROP_DEFAULT_LNG = 73.8265;

export const CAMPUS_MAX_DELIVERY_RADIUS_METERS = 2000;
export const CAMPUS_BATCH_RADIUS_METERS = 500;

export interface CampusSpotCoordinate {
  name: string;
  lat: number;
  lng: number;
}

export const CAMPUS_HOSTEL_BENCHMARKS: readonly CampusSpotCoordinate[] = [
  { name: "Hostel Block A", lat: 18.4485, lng: 73.8267 },
  { name: "Boys Hostel 1 Gate", lat: 18.4482, lng: 73.8265 },
  { name: "Boys Hostel 2 Gate", lat: 18.4488, lng: 73.8270 },
  { name: "Girls Hostel Reception", lat: 18.4475, lng: 73.8258 },
  { name: "Central Library Porch", lat: 18.4490, lng: 73.8260 },
  { name: "Engineering Building Front", lat: 18.4495, lng: 73.8265 },
  { name: "Zeal Polytechnic Lawn", lat: 18.4480, lng: 73.8275 },
] as const;

export interface GeoPoint {
  type: "Point";
  coordinates: [number, number]; // GeoJSON order: [longitude, latitude]
}

export function toGeoPoint(lat: number, lng: number): GeoPoint | null {
  if (!Number.isFinite(lat) || !Number.isFinite(lng)) return null;
  if (lat < -90 || lat > 90 || lng < -180 || lng > 180) return null;
  return {
    type: "Point",
    coordinates: [Number(lng), Number(lat)],
  };
}
