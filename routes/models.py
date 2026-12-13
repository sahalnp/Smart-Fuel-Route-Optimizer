from django.db import models

class FuelPrice(models.Model):
    station_id = models.CharField(
        max_length=100,
        unique=True
    )
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    truckstop_name = models.CharField(
        max_length=200,
        null=True,
        blank=True
    )
    fuel_price = models.FloatField(null=True, blank=True)
    address = models.CharField(
        max_length=300,
        null=True,
        blank=True
    )
    city = models.CharField(
        max_length=100,
        null=True,
        blank=True
    )
    state = models.CharField(
        max_length=100,
        null=True,
        blank=True
    )
    rack_id = models.CharField(
        max_length=100,
        null=True,
        blank=True
    )