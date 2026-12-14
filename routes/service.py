import math
from functools import lru_cache
from pathlib import Path

import pandas as pd
import requests
from geopy.geocoders import Nominatim
from pyproj import Transformer
from shapely.geometry import LineString, Point

from .models import FuelPrice

BASE_DIR = Path(__file__).resolve().parent.parent
CANADIAN_PROVINCES = {"AB", "BC", "MB", "NB", "NL", "NS", "NT", "NU", "ON", "PE", "QC", "SK", "YT"}
geolocator = Nominatim(user_agent="fuel_route_optimizer")
_last_csv_mtime = None
_stations_cache = None

def calculate_fuel_cost(distance, fuel_price):
    fuel_consumed = distance / 10
    tank_capacity = 500 / 10
    fuel_remaining = tank_capacity - fuel_consumed
    if fuel_remaining < 0:
        return None
    fuel_needed = 50 - fuel_remaining
    fuel_cost = fuel_needed * fuel_price
    return {
        "fuel_needed": round(fuel_needed, 2),
        "fuel_cost": round(fuel_cost, 2)
    }

def _get_cached_stations():
    global _stations_cache
    if _stations_cache is None:
        _stations_cache = list(
            FuelPrice.objects.filter(
                latitude__isnull=False,
                longitude__isnull=False,
            ).values("station_id", "truckstop_name", "fuel_price", "latitude", "longitude")
        )
    return _stations_cache

def get_nearby_stations(route_coordinates, max_distance_miles=5, max_range_miles=500):
    if not route_coordinates:
        return []
    lons = [lon for lon, _ in route_coordinates]
    lats = [lat for _, lat in route_coordinates]
    start_lon, start_lat = route_coordinates[0]
    deg_pad = max(0.2, max_distance_miles / 40.0)
    range_miles = max_range_miles + max_distance_miles
    lat_pad = range_miles / 69.0
    lon_pad = range_miles / (69.0 * max(0.2, math.cos(math.radians(start_lat))))

    min_lat = max(min(lats) - deg_pad, start_lat - lat_pad)
    max_lat = min(max(lats) + deg_pad, start_lat + lat_pad)
    min_lon = max(min(lons) - deg_pad, start_lon - lon_pad)
    max_lon = min(max(lons) + deg_pad, start_lon + lon_pad)

    transformer = Transformer.from_crs(
        "EPSG:4326",
        "EPSG:5070",
        always_xy=True
    )
    route = LineString([
        transformer.transform(lon, lat)
        for lon, lat in route_coordinates
    ])
    near = []
    for station in _get_cached_stations():
        lat = station["latitude"]
        lon = station["longitude"]
        if not (min_lat <= lat <= max_lat and min_lon <= lon <= max_lon):
            continue
        point = Point(transformer.transform(lon, lat))
        distance_from_route = route.distance(point) / 1609.344
        if distance_from_route > max_distance_miles:
            continue
        distance_from_start = route.project(point) / 1609.344
        if not (0 < distance_from_start <= max_range_miles):
            continue
        fuel_cost_data = calculate_fuel_cost(distance_from_start, station["fuel_price"])
        near.append({
            "station_id": station["station_id"],
            "name": station["truckstop_name"],
            "price": float(station["fuel_price"]),
            "latitude": station["latitude"],
            "longitude": station["longitude"],
            "fuel_needed when reach there": fuel_cost_data["fuel_needed"] if fuel_cost_data else None,
            "fuel_cost ": fuel_cost_data["fuel_cost"] if fuel_cost_data else None,
            "distance_from_route": round(distance_from_route, 2),
            "distance_from_start": round(distance_from_start, 2)
        })
    return sorted(near, key=lambda x: (x["price"], x["distance_from_start"]))

@lru_cache(maxsize=256)
def get_coordinates(address, country_codes="us"):
    location = geolocator.geocode(address, country_codes=country_codes, timeout=10)
    if not location:
        raise ValueError("Location not found")
    return {
        "latitude": location.latitude,
        "longitude": location.longitude
    }

@lru_cache(maxsize=256)
def _fetch_osrm_route(start_lon, start_lat, finish_lon, finish_lat):
    url = (
        "https://router.project-osrm.org/route/v1/driving/"
        f"{start_lon},{start_lat};{finish_lon},{finish_lat}"
    )
    params = {
        "overview": "simplified",
        "geometries": "geojson"
    }
    response = requests.get(url, params=params, timeout=30)
    response.raise_for_status()
    data = response.json()
    if data["code"] != "Ok" or not data.get("routes"):
        return None
    route = data["routes"][0]
    return {
        "distance_miles": round(route["distance"] / 1609.344, 2),
        "duration_minutes": round(route["duration"] / 60, 2),
        "coordinates": route["geometry"]["coordinates"]
    }

def get_route_info(start, finish):
    return _fetch_osrm_route(
        start["longitude"],
        start["latitude"],
        finish["longitude"],
        finish["latitude"],
    )
    
def _clean_str(val):
    return None if pd.isna(val) else str(val)

def _clean_float(val):
    return None if pd.isna(val) else float(val)

def sync_fuel_prices_from_csv(geocode=True, limit=None, force=False):
    global _last_csv_mtime
    csv_path = BASE_DIR / "fuel-prices-for-be-assessment.csv"
    if not csv_path.exists():
        raise ValueError("Fuel prices CSV file is required")

    current_mtime = csv_path.stat().st_mtime
    if not force and _last_csv_mtime == current_mtime:
        return {"created": 0, "updated": 0, "deleted": 0, "skipped": True}

    df = pd.read_csv(csv_path)
    df["station_id_str"] = df["OPIS Truckstop ID"].astype(str).str.strip()
    df = df.drop_duplicates(subset=["station_id_str"])

    csv_ids = set(df["station_id_str"])
    existing_map = {obj.station_id: obj for obj in FuelPrice.objects.all()}

    stale_ids = [sid for sid in existing_map if sid not in csv_ids]
    deleted_count = 0
    if stale_ids:
        deleted_count, _ = FuelPrice.objects.filter(station_id__in=stale_ids).delete()

    city_cache = {}
    to_create = []
    to_update = []
    processed_new = 0

    for _, row in df.iterrows():
        sid = row["station_id_str"]
        name = _clean_str(row["Truckstop Name"])
        price = _clean_float(row["Retail Price"])
        address = _clean_str(row["Address"])
        city = _clean_str(row["City"])
        state = _clean_str(row["State"])
        rack_id = _clean_str(row["Rack ID"])

        if sid in existing_map:
            obj = existing_map[sid]
            location_changed = (obj.city != city or obj.state != state)
            fields_changed = (
                obj.truckstop_name != name
                or obj.fuel_price != price
                or obj.address != address
                or location_changed
                or obj.rack_id != rack_id
            )
            if fields_changed:
                obj.truckstop_name = name
                obj.fuel_price = price
                obj.address = address
                obj.city = city
                obj.state = state
                obj.rack_id = rack_id
                if geocode and location_changed:
                    coord = _geocode_station(address, city, state, city_cache)
                    obj.latitude = coord["latitude"]
                    obj.longitude = coord["longitude"]
                to_update.append(obj)
        else:
            if limit is not None and processed_new >= limit:
                continue
            processed_new += 1
            coord = (
                _geocode_station(address, city, state, city_cache)
                if geocode
                else {"latitude": None, "longitude": None}
            )
            to_create.append(
                FuelPrice(
                    station_id=sid,
                    latitude=coord["latitude"],
                    longitude=coord["longitude"],
                    truckstop_name=name,
                    fuel_price=price,
                    address=address,
                    city=city,
                    state=state,
                    rack_id=rack_id,
                )
            )

    if to_update:
        FuelPrice.objects.bulk_update(
            to_update,
            ["truckstop_name", "fuel_price", "address", "city", "state", "rack_id", "latitude", "longitude"],
            batch_size=500,
        )
    if to_create:
        FuelPrice.objects.bulk_create(to_create, batch_size=500, ignore_conflicts=True)

    if to_create or to_update or deleted_count:
        global _stations_cache
        _stations_cache = None

    _last_csv_mtime = current_mtime
    return {
        "created": len(to_create),
        "updated": len(to_update),
        "deleted": deleted_count,
        "skipped": False,
    }

def recommend_fuel_stops(route_coordinates, max_range_miles=500, mileage_mpg=10):
    # sync_fuel_prices_from_csv(geocode=True)
    return get_nearby_stations(route_coordinates, max_range_miles=max_range_miles)

def _geocode_station(address, city, state, city_cache):
    city_clean = str(city or "").strip()
    state_clean = str(state or "").strip()
    country = "ca" if state_clean.upper() in CANADIAN_PROVINCES else "us"
    city_key = (city_clean.lower(), state_clean.lower())
    if city_key not in city_cache:
        for query in (
            f"{city_clean}, {state_clean}",
            f"{address}, {city_clean}, {state_clean}",
        ):
            try:
                city_cache[city_key] = get_coordinates(query, country_codes=country)
                break
            except Exception:
                continue
        else:
            city_cache[city_key] = {"latitude": None, "longitude": None}
    return city_cache[city_key]

def load_fuel_prices_from_csv(route_info=None, request=None, geocode=True, limit=None):
    sync_fuel_prices_from_csv(geocode=geocode, limit=limit, force=True)
    if route_info and "coordinates" in route_info:
        return get_nearby_stations(route_coordinates=route_info["coordinates"], max_distance_miles=5, max_range_miles=500)
    return FuelPrice.objects.count()
