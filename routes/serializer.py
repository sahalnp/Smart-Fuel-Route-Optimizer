from rest_framework import serializers

class VehicleSerializer(serializers.Serializer):
    max_range_miles = serializers.FloatField(default=500)
    mileage_mpg = serializers.FloatField(default=10)
    


class RouteRequestSerializer(serializers.Serializer):
    start = serializers.CharField()
    finish = serializers.CharField()
    vehicle = VehicleSerializer(required=False)
    
class VehicleResponseSerializer(serializers.Serializer):
    max_range_miles = serializers.FloatField()
    mileage_mpg = serializers.FloatField()
    tank_capacity = serializers.FloatField()


class RouteResponseSerializer(serializers.Serializer):
    start = serializers.CharField()
    finish = serializers.CharField()
    distance_miles = serializers.FloatField()
    fuel_needed_gallons = serializers.FloatField()
    vehicle = VehicleResponseSerializer()
    fuel_stops = serializers.ListField(required=False)
    
    