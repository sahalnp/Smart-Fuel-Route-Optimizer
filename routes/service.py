import requests
from .models import FuelPrice
from geopy.geocoders import Nominatim
import pandas as pd
from pathlib import Path
from shapely.geometry import LineString, Point
from pyproj import Transformer


BASE_DIR = Path(__file__).resolve().parent.parent
geolocator = Nominatim(
    user_agent="fuel_route_optimizer"
)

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

def get_nearby_stations(route_coordinates, max_distance_miles=5, max_range_miles=500):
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
    stations = FuelPrice.objects.filter(latitude__isnull=False,longitude__isnull=False)
    for station in stations:
        point = Point(transformer.transform(station.longitude,station.latitude))
        distance_from_route = route.distance(point) / 1609.344
        distance_from_start = route.project(point) / 1609.344
        fuel_cost_data = calculate_fuel_cost(distance_from_start, station.fuel_price)
        if (distance_from_route <= max_distance_miles and 0 < distance_from_start <= max_range_miles):
            near.append({
                "station_id": station.station_id,
                "name": station.truckstop_name,
                "price": float(station.fuel_price),
                "latitude": station.latitude,
                "longitude": station.longitude,
                "fuel_needed when reach there": fuel_cost_data["fuel_needed"] if fuel_cost_data else None,
                "fuel_cost ": fuel_cost_data["fuel_cost"] if fuel_cost_data else None,
                "distance_from_route": round(distance_from_route, 2),
                "distance_from_start": round(distance_from_start, 2)
            })
    return sorted(near,key=lambda x: x["distance_from_start"])   

def get_coordinates(address):
    location = geolocator.geocode(address,country_codes="us",timeout=10)
    if not location:
        raise ValueError("Location not found")
    return {
        "latitude": location.latitude,
        "longitude": location.longitude
    }
    
def get_route_info(start, finish):
    url = (
        "https://router.project-osrm.org/route/v1/driving/"
        f"{start['longitude']},{start['latitude']};"
        f"{finish['longitude']},{finish['latitude']}"
    )
    params = {
        "overview": "full",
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
    
def recommend_fuel_stops(route_coordinates, max_range_miles=500, mileage_mpg=10):
    return get_nearby_stations(route_coordinates, max_range_miles=max_range_miles)

def _geocode_station(address, city, state, city_cache):
    city_key = (str(city).strip().lower(), str(state).strip().lower())
    if city_key not in city_cache:
        try:
            city_cache[city_key] = get_coordinates(f"{city}, {state}")
        except Exception:
            try:
                city_cache[city_key] = get_coordinates(f"{address}, {city}, {state}")
            except Exception:
                city_cache[city_key] = {"latitude": None, "longitude": None}
    return city_cache[city_key]

def load_fuel_prices_from_csv(route_info=None, request=None, geocode=True, limit=None):
    csv_path = BASE_DIR / "fuel-prices-for-be-assessment.csv"
    if not csv_path.exists():
        raise ValueError("Fuel prices CSV file is required")
    df = pd.read_csv(csv_path).drop_duplicates(subset=["OPIS Truckstop ID"])
    existing_ids = set(FuelPrice.objects.values_list("station_id", flat=True))
    new_rows = df[~df["OPIS Truckstop ID"].astype(str).isin(existing_ids)]
    if limit is not None:
        new_rows = new_rows.head(limit)

    city_cache = {}
    fuel_stations = []
    for _, row in new_rows.iterrows():
        coord = (
            _geocode_station(row["Address"], row["City"], row["State"], city_cache)
            if geocode
            else {"latitude": None, "longitude": None}
        )
        fuel_stations.append(
            FuelPrice(
                station_id=str(row["OPIS Truckstop ID"]),
                latitude=coord["latitude"],
                longitude=coord["longitude"],
                truckstop_name=row["Truckstop Name"],
                fuel_price=row["Retail Price"],
                address=row["Address"],
                city=row["City"],
                state=row["State"],
                rack_id=row["Rack ID"]
            )
        )
        if len(fuel_stations) >= 500:
            FuelPrice.objects.bulk_create(fuel_stations, batch_size=500, ignore_conflicts=True)
            fuel_stations.clear()

    if fuel_stations:
        FuelPrice.objects.bulk_create(fuel_stations, batch_size=500, ignore_conflicts=True)

    if route_info and "coordinates" in route_info:
        return get_nearby_stations(route_coordinates=route_info["coordinates"], max_distance_miles=5, max_range_miles=500)
    return FuelPrice.objects.count()
