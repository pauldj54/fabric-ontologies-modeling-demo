"""Generate deterministic synthetic GridImpact data as CSV files."""

from __future__ import annotations

import argparse
import csv
import math
import random
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path


DEFAULT_SEED = 20261222
DEFAULT_END_DATE = date(2026, 12, 22)
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[1] / "data" / "generated" / "gridimpact"
COLD_SNAP_DAYS = 4
TRANSFORMER_POWER_FACTOR = 0.9

TABLE_FIELDS = {
    "substations": (
        "SubstationId",
        "Name",
        "Latitude",
        "Longitude",
        "Owner",
        "NearestWeatherStationId",
        "LastInspectionDate",
    ),
    "transformers": (
        "AssetId",
        "RatedKva",
        "CommissioningDate",
        "SubstationId",
        "Manufacturer",
        "LastInspectionDate",
    ),
    "points_of_delivery": (
        "PodId",
        "TransformerId",
        "Segment",
        "AnnualKwh",
    ),
    "meters": (
        "AssetId",
        "PodId",
        "Type",
        "CommissioningDate",
        "Manufacturer",
        "LastInspectionDate",
    ),
    "weather_stations": (
        "WeatherStationId",
        "Name",
        "Latitude",
        "Longitude",
        "ElevationM",
        "ClimateZoneCode",
        "Owner",
        "LastInspectionDate",
    ),
    "weather_forecast": (
        "ForecastId",
        "WeatherStationId",
        "ValidDate",
        "LeadDays",
        "RunDate",
        "ModelName",
        "ForecastMinC",
        "ObservedMinC",
    ),
    "transformer_load": ("Timestamp", "TransformerId", "LoadKw"),
    "weather_observation": ("Timestamp", "WeatherStationId", "TempC", "WindSpeedMs"),
}

SUBSTATION_WEATHER = {
    "SUB-01": "WX-01",
    "SUB-02": "WX-01",
    "SUB-03": "WX-02",
    "SUB-04": "WX-02",
    "SUB-05": "WX-03",
    "SUB-06": "WX-03",
}

TRANSFORMER_SUBSTATIONS = (
    "SUB-01",
    "SUB-01",
    "SUB-02",
    "SUB-02",
    "SUB-03",
    "SUB-03",
    "SUB-04",
    "SUB-04",
    "SUB-05",
    "SUB-06",
)

COLD_SNAP_TRANSFORMER_RATIOS = {
    "TR-007": (1.125, 1.15, 1.175),
    "TR-003": (0.875, 0.90, 0.925),
    "TR-009": (0.89, 0.915, 0.94),
}


def _date_range(end_date: date) -> tuple[date, date]:
    return end_date - timedelta(days=29), end_date


def _timestamp(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def generate_datasets(seed: int, end_date: date) -> dict[str, list[dict[str, str]]]:
    """Build all eight datasets in memory using only the Python standard library."""
    rng = random.Random(seed)
    start_date, end_date = _date_range(end_date)
    cold_snap_start = end_date - timedelta(days=6)

    weather_stations = [
        {
            "WeatherStationId": f"WX-{index:02d}",
            "Name": f"Weather Station {index:02d}",
            "Latitude": f"{50.80 + index * 0.035:.5f}",
            "Longitude": f"{6.80 + index * 0.045:.5f}",
            "ElevationM": str((82, 146, 213)[index - 1]),
            "ClimateZoneCode": ("Cfb", "Cfb", "Dfb")[index - 1],
            "Owner": ("Grid Operations", "Regional Weather Service", "Grid Operations")[
                (index - 1) % 3
            ],
            "LastInspectionDate": (end_date - timedelta(days=35 + index * 11)).isoformat(),
        }
        for index in range(1, 4)
    ]

    substations = [
        {
            "SubstationId": f"SUB-{index:02d}",
            "Name": f"Grid Substation {index:02d}",
            "Latitude": f"{50.70 + index * 0.041:.5f}",
            "Longitude": f"{6.70 + index * 0.052:.5f}",
            "Owner": ("North Grid", "Central Grid", "South Grid")[(index - 1) % 3],
            "NearestWeatherStationId": SUBSTATION_WEATHER[f"SUB-{index:02d}"],
            "LastInspectionDate": (end_date - timedelta(days=20 + index * 23)).isoformat(),
        }
        for index in range(1, 7)
    ]

    transformer_rows: list[dict[str, str]] = []
    transformer_ratings: dict[str, int] = {}
    transformer_weather: dict[str, str] = {}
    ratings = (250, 630, 400, 250, 630, 400, 400, 630, 250, 400)
    manufacturers = ("Northwind Electric", "Contoso Grid", "Fabrikam Power")

    for index, substation_id in enumerate(TRANSFORMER_SUBSTATIONS, start=1):
        transformer_id = f"TR-{index:03d}"
        commissioned = date(1981, 6, 15) if transformer_id == "TR-007" else date(
            1978 + (index * 4) % 44, 1 + index % 12, 1 + index % 27
        )
        rated_kva = ratings[index - 1]
        transformer_ratings[transformer_id] = rated_kva
        transformer_weather[transformer_id] = SUBSTATION_WEATHER[substation_id]
        transformer_rows.append(
            {
                "AssetId": transformer_id,
                "RatedKva": str(rated_kva),
                "CommissioningDate": commissioned.isoformat(),
                "SubstationId": substation_id,
                "Manufacturer": manufacturers[(index - 1) % len(manufacturers)],
                "LastInspectionDate": (end_date - timedelta(days=15 + index * 19)).isoformat(),
            }
        )

    points_of_delivery: list[dict[str, str]] = []
    meters: list[dict[str, str]] = []
    meter_manufacturers = ("Contoso Metering", "Fabrikam Instruments")
    for index in range(1, 1001):
        pod_id = f"POD-{index:04d}"
        transformer_id = f"TR-{(index - 1) // 100 + 1:03d}"
        segment = "household" if index % 5 else "commercial"
        annual_kwh = rng.randint(1800, 7200) if segment == "household" else rng.randint(12000, 95000)
        points_of_delivery.append(
            {
                "PodId": pod_id,
                "TransformerId": transformer_id,
                "Segment": segment,
                "AnnualKwh": str(annual_kwh),
            }
        )
        meter_date = date(2010, 1, 1) + timedelta(days=rng.randrange(0, 16 * 365))
        meters.append(
            {
                "AssetId": f"MTR-{index:04d}",
                "PodId": pod_id,
                "Type": "smart" if rng.random() < 0.72 else "conventional",
                "CommissioningDate": meter_date.isoformat(),
                "Manufacturer": meter_manufacturers[index % len(meter_manufacturers)],
                "LastInspectionDate": (end_date - timedelta(days=10 + index % 700)).isoformat(),
            }
        )

    weather_rows: list[dict[str, str]] = []
    temperature_by_hour: dict[tuple[str, datetime], float] = {}
    daily_minimum_by_station_day: dict[tuple[str, date], float] = {}
    day_count = (end_date - start_date).days + 1
    for day_offset in range(day_count):
        day = start_date + timedelta(days=day_offset)
        cold_day = (day - cold_snap_start).days
        for station_index in range(1, 4):
            station_id = f"WX-{station_index:02d}"
            if 0 <= cold_day < COLD_SNAP_DAYS:
                daily_mean = -8.5 - 0.9 * (station_index - 1) - 0.4 * (cold_day % 2)
            else:
                daily_mean = 9.0 - 1.7 * (station_index - 1) + 1.2 * (day_offset % 6 - 2.5) / 2.5

            for hour in range(24):
                hour_start = datetime.combine(day, time(hour), tzinfo=timezone.utc)
                diurnal = 1.4 * math.sin((hour - 8) * 2 * math.pi / 24)
                temperature = daily_mean + diurnal + rng.uniform(-0.65, 0.65)
                temperature = round(temperature, 2)
                temperature_by_hour[(station_id, hour_start)] = temperature
                day_key = (station_id, day)
                daily_minimum_by_station_day[day_key] = min(
                    temperature,
                    daily_minimum_by_station_day.get(day_key, temperature),
                )
                wind_speed = rng.uniform(4.0, 13.0) if 0 <= cold_day < COLD_SNAP_DAYS else rng.uniform(1.0, 10.0)
                weather_rows.append(
                    {
                        "Timestamp": _timestamp(hour_start),
                        "WeatherStationId": station_id,
                        "TempC": f"{temperature:.2f}",
                        "WindSpeedMs": f"{wind_speed:.2f}",
                    }
                )

    forecast_rows: list[dict[str, str]] = []
    for day_offset in range(day_count):
        valid_date = start_date + timedelta(days=day_offset)
        cold_day = (valid_date - cold_snap_start).days
        for station_index in range(1, 4):
            station_id = f"WX-{station_index:02d}"
            observed_minimum = daily_minimum_by_station_day[(station_id, valid_date)]
            for lead_days in range(1, 4):
                if 0 <= cold_day < COLD_SNAP_DAYS:
                    forecast_error = 2.5 + lead_days + rng.uniform(-0.2, 0.2)
                else:
                    forecast_error = rng.uniform(-0.6, 0.6) * lead_days
                forecast_rows.append(
                    {
                        "ForecastId": (
                            f"{station_id}-{valid_date:%Y%m%d}-L{lead_days}"
                        ),
                        "WeatherStationId": station_id,
                        "ValidDate": valid_date.isoformat(),
                        "LeadDays": str(lead_days),
                        "RunDate": (valid_date - timedelta(days=lead_days)).isoformat(),
                        "ModelName": "GridImpact Demo Model",
                        "ForecastMinC": f"{observed_minimum + forecast_error:.2f}",
                        "ObservedMinC": f"{observed_minimum:.2f}",
                    }
                )

    load_rows: list[dict[str, str]] = []
    for day_offset in range(day_count):
        day = start_date + timedelta(days=day_offset)
        cold_day = (day - cold_snap_start).days
        for transformer_index, transformer in enumerate(transformer_rows, start=1):
            transformer_id = transformer["AssetId"]
            rated_kva = transformer_ratings[transformer_id]
            station_id = transformer_weather[transformer_id]
            for quarter in range(96):
                hour, minute = divmod(quarter * 15, 60)
                instant = datetime.combine(day, time(hour, minute), tzinfo=timezone.utc)
                hour_start = instant.replace(minute=0)
                temperature = temperature_by_hour[(station_id, hour_start)]
                hour_of_day = hour + minute / 60

                morning_peak = math.exp(-((hour_of_day - 8.0) / 2.0) ** 2)
                evening_peak = math.exp(-((hour_of_day - 19.0) / 2.5) ** 2)
                ratio = (
                    0.49
                    + 0.10 * morning_peak
                    + 0.19 * evening_peak
                    + max(0.0, 8.0 - temperature) * 0.003
                    + rng.uniform(-0.008, 0.008)
                )

                if 0 <= cold_day < 3 and 17 <= hour < 21:
                    scenario_ratios = COLD_SNAP_TRANSFORMER_RATIOS.get(transformer_id)
                    if scenario_ratios is not None:
                        ratio = scenario_ratios[cold_day] + rng.uniform(-0.004, 0.004)

                load_kw = rated_kva * TRANSFORMER_POWER_FACTOR * ratio
                load_rows.append(
                    {
                        "Timestamp": _timestamp(instant),
                        "TransformerId": transformer_id,
                        "LoadKw": f"{load_kw:.2f}",
                    }
                )

    return {
        "substations": substations,
        "transformers": transformer_rows,
        "points_of_delivery": points_of_delivery,
        "meters": meters,
        "weather_stations": weather_stations,
        "weather_forecast": forecast_rows,
        "transformer_load": load_rows,
        "weather_observation": weather_rows,
    }


def write_datasets(
    output_dir: Path, seed: int = DEFAULT_SEED, end_date: date = DEFAULT_END_DATE
) -> dict[str, int]:
    datasets = generate_datasets(seed, end_date)
    output_dir.mkdir(parents=True, exist_ok=True)
    row_counts: dict[str, int] = {}
    for table_name, fields in TABLE_FIELDS.items():
        rows = datasets[table_name]
        with (output_dir / f"{table_name}.csv").open(
            "w", newline="", encoding="utf-8"
        ) as output_file:
            writer = csv.DictWriter(output_file, fieldnames=fields, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        row_counts[table_name] = len(rows)
    legacy_fields = ("Timestamp", "WeatherStationId", "TempC")
    with (output_dir / "weather_temperature.csv").open(
        "w", newline="", encoding="utf-8"
    ) as output_file:
        writer = csv.DictWriter(output_file, fieldnames=legacy_fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(
            {field: row[field] for field in legacy_fields}
            for row in datasets["weather_observation"]
        )
    row_counts["weather_temperature"] = len(datasets["weather_observation"])
    return row_counts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--end-date", type=date.fromisoformat, default=DEFAULT_END_DATE)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()

    row_counts = write_datasets(args.output_dir, args.seed, args.end_date)
    print(f"Wrote GridImpact CSVs to {args.output_dir.resolve()}")
    for table_name, count in row_counts.items():
        print(f"{table_name}: {count:,} rows")


if __name__ == "__main__":
    main()
