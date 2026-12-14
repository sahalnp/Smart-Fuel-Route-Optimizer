from concurrent.futures import ThreadPoolExecutor

from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializer import RouteRequestSerializer, RouteResponseSerializer
from .service import get_coordinates, get_route_info, recommend_fuel_stops


class RouteOptimizer(APIView):
    def post(self, request):
        serializer = RouteRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        start_place = serializer.validated_data["start"]
        finish_place = serializer.validated_data["finish"]
        vehicle_data = serializer.validated_data.get("vehicle", {})

        try:
            with ThreadPoolExecutor(max_workers=2) as executor:
                start_future = executor.submit(get_coordinates, start_place)
                finish_future = executor.submit(get_coordinates, finish_place)
                start_coords = start_future.result()
                finish_coords = finish_future.result()
        except ValueError:
            return Response(
                {"error": "Could not find coordinates for the provided locations."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        route_info = get_route_info(start_coords, finish_coords)
        if route_info is None:
            return Response(
                {"error": "Could not calculate route information."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        distance_miles = route_info["distance_miles"]
        max_range_miles = vehicle_data.get("max_range_miles", 500)
        mileage_mpg = vehicle_data.get("mileage_mpg", 10)
        fuel_needed_gallons = distance_miles / mileage_mpg
        tank_capacity = max_range_miles / mileage_mpg
        fuel_stops = recommend_fuel_stops(route_info["coordinates"], max_range_miles, mileage_mpg)

        response_data = {
            "start": start_place,
            "finish": finish_place,
            "distance_miles": distance_miles,
            "fuel_needed_gallons": fuel_needed_gallons,
            "vehicle": {
                "max_range_miles": max_range_miles,
                "mileage_mpg": mileage_mpg,
                "tank_capacity": tank_capacity,
            },
            "fuel_stops": fuel_stops,
        }
        return Response(RouteResponseSerializer(response_data).data)