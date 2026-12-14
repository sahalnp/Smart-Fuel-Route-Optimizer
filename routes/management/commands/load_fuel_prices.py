from django.core.management.base import BaseCommand

from routes.models import FuelPrice
from routes.service import _geocode_station, load_fuel_prices_from_csv


class Command(BaseCommand):
    help = "Load fuel prices from CSV into the database and optionally geocode missing coordinates."

    def add_arguments(self, parser):
        parser.add_argument(
            "--no-geocode",
            action="store_true",
            help="Insert CSV rows immediately without geocoding.",
        )
        parser.add_argument(
            "--geocode-missing",
            action="store_true",
            help="Geocode existing FuelPrice rows that have null latitude/longitude.",
        )
        parser.add_argument(
            "--limit",
            type=int,
            default=None,
            help="Maximum number of rows to process.",
        )

    def handle(self, *args, **options):
        if options["geocode_missing"]:
            seen = set()
            unique_places = []
            for city, state, address in FuelPrice.objects.filter(
                latitude__isnull=True
            ).values_list("city", "state", "address"):
                key = (city, state)
                if key not in seen:
                    seen.add(key)
                    unique_places.append((city, state, address))
            if options["limit"]:
                unique_places = unique_places[: options["limit"]]

            city_cache = {}
            updated = 0
            for city, state, address in unique_places:
                coord = _geocode_station(address, city, state, city_cache)
                if coord["latitude"] is not None and coord["longitude"] is not None:
                    count = FuelPrice.objects.filter(
                        city=city, state=state, latitude__isnull=True
                    ).update(latitude=coord["latitude"], longitude=coord["longitude"])
                    updated += count
            self.stdout.write(self.style.SUCCESS(f"Geocoded {updated} stations."))
            return

        total = load_fuel_prices_from_csv(
            geocode=not options["no_geocode"],
            limit=options["limit"],
        )
        self.stdout.write(self.style.SUCCESS(f"Total FuelPrice rows in DB: {total}"))
