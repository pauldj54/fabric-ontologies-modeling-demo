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
WEATHER_EXTENSION_TABLES = (
    "observation_types", "weather_observations", "weather_forecast_measures",
)

TABLE_FIELDS = {
    "calendar_dates": ("Date", "Year", "Quarter", "MonthNumber", "Month", "Day", "WeekdayNumber", "Weekday"),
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
    "meter_registers": ("RegisterId", "MeterId", "Quantity", "Multiplier"),
    "meter_reading_types": ("ReadingTypeId", "Description", "Unit"),
    "reading_statuses": ("StatusId", "Description"),
    "meter_readings": (
        "ReadingId", "RegisterId", "ReadingTypeId", "StatusId", "ReadingTimestamp",
        "ValueKwh", "IntervalStart", "IntervalEnd",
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
    "observation_types": ("ObservationTypeId", "Name", "Unit"),
    "weather_observations": (
        "ObservationId", "WeatherStationId", "ObservationTypeId", "ObservationTimestamp", "Value",
    ),
    "weather_forecast_measures": (
        "ForecastMeasureId", "WeatherStationId", "ObservationTypeId", "ValidDate",
        "RunDate", "LeadDays", "Statistic", "ForecastValue",
    ),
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


def generate_calendar(end_date: date) -> list[dict[str, str]]:
    """Create full UTC calendar years spanning the scenario and its forecast horizon."""
    calendar_start = date(min(1970, (end_date - timedelta(days=32)).year), 1, 1)
    calendar_end = date((end_date + timedelta(days=7)).year + 1, 12, 31)
    months = ("January", "February", "March", "April", "May", "June", "July",
              "August", "September", "October", "November", "December")
    weekdays = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
    rows = []
    current_date = calendar_start
    while current_date <= calendar_end:
        rows.append({
            "Date": current_date.isoformat(),
            "Year": current_date.year,
            "Quarter": (current_date.month - 1) // 3 + 1,
            "MonthNumber": current_date.month,
            "Month": months[current_date.month - 1],
            "Day": current_date.day,
            "WeekdayNumber": current_date.isoweekday(),
            "Weekday": weekdays[current_date.weekday()],
        })
        current_date += timedelta(days=1)
    return rows


def generate_datasets(
    seed: int, end_date: date, weather_source_dir: Path | None = None,
) -> dict[str, list[dict[str, str]]]:
    """Build the datasets in memory using only the Python standard library."""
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

    # Use a separate RNG so extending this scenario never changes existing datasets.
    meter_rng = random.Random(f"{seed}:meter_readings")
    selected_meters = [
        next(meter for meter in meters[offset:offset + 100] if meter["Type"] == "smart")
        for offset in range(0, 1000, 100)
    ]
    registers = [
        {
            "RegisterId": f"REG-{meter['AssetId']}",
            "MeterId": meter["AssetId"],
            "Quantity": "Imported energy",
            "Multiplier": "1",
        }
        for meter in selected_meters
    ]
    reading_types = [
        {"ReadingTypeId": "INTERVAL", "Description": "Interval energy consumption", "Unit": "kWh"},
        {"ReadingTypeId": "ACCUMULATION", "Description": "Cumulative energy register", "Unit": "kWh"},
    ]
    statuses = [
        {"StatusId": "M", "Description": "Measured"},
        {"StatusId": "E", "Description": "Estimated"},
        {"StatusId": "I", "Description": "Invalid"},
        {"StatusId": "N", "Description": "Missing"},
    ]
    readings = []
    period_start = datetime.combine(end_date - timedelta(days=6), time.min, tzinfo=timezone.utc)
    for register_index, register in enumerate(registers):
        cumulative_wh = 10000000 + register_index * 100000
        for hour_index in range(7 * 24 + 1):
            instant = period_start + timedelta(hours=hour_index)
            if hour_index % 24 == 0:
                readings.append({
                    "ReadingId": f"{register['RegisterId']}-A-{instant:%Y%m%d%H}",
                    "RegisterId": register["RegisterId"], "ReadingTypeId": "ACCUMULATION",
                    "StatusId": "M", "ReadingTimestamp": _timestamp(instant),
                    "ValueKwh": f"{cumulative_wh / 1000:.3f}",
                    "IntervalStart": "", "IntervalEnd": "",
                })
            if hour_index == 7 * 24:
                break
            hour = instant.hour
            daily_pattern = 0.18 + 0.22 * math.exp(-((hour - 8) / 2.5) ** 2)
            daily_pattern += 0.55 * math.exp(-((hour - 19) / 3) ** 2)
            energy_wh = round(1000 * (daily_pattern + register_index * 0.015 + meter_rng.uniform(0, 0.08)))
            cumulative_wh += energy_wh
            status = "E" if (register_index, hour_index) in {(0, 10), (4, 90)} else "M"
            if (register_index, hour_index) == (1, 40):
                status = "I"
            elif (register_index, hour_index) == (2, 70):
                status = "N"
            interval_end = instant + timedelta(hours=1)
            readings.append({
                "ReadingId": f"{register['RegisterId']}-I-{instant:%Y%m%d%H}",
                "RegisterId": register["RegisterId"], "ReadingTypeId": "INTERVAL",
                "StatusId": status, "ReadingTimestamp": _timestamp(interval_end),
                "ValueKwh": f"{energy_wh / 1000:.3f}" if status in {"M", "E"} else "",
                "IntervalStart": _timestamp(instant), "IntervalEnd": _timestamp(interval_end),
            })

    extension_weather = weather_rows
    extension_forecasts = forecast_rows
    if weather_source_dir is not None:
        sources = []
        for name in ("weather_observation", "weather_forecast"):
            with (weather_source_dir / f"{name}.csv").open(
                newline="", encoding="utf-8"
            ) as source_file:
                reader = csv.DictReader(source_file)
                if reader.fieldnames != list(TABLE_FIELDS[name]):
                    raise ValueError(f"{name}: headers do not match the data contract")
                sources.append(list(reader))
        extension_weather, extension_forecasts = sources

    observation_types = [
        {"ObservationTypeId": "TEMP", "Name": "Temperature", "Unit": "°C"},
        {"ObservationTypeId": "WIND", "Name": "Wind speed", "Unit": "m/s"},
    ]
    observation_start = end_date - timedelta(days=9)
    observations = []
    daily_wind: dict[tuple[str, date], list[float]] = {}
    for row in extension_weather:
        day = date.fromisoformat(row["Timestamp"][:10])
        if not observation_start <= day <= end_date:
            continue
        station = row["WeatherStationId"]
        daily_wind.setdefault((station, day), []).append(float(row["WindSpeedMs"]))
        for type_id, field in (("TEMP", "TempC"), ("WIND", "WindSpeedMs")):
            observations.append({
                "ObservationId": f"{station}-{row['Timestamp']}-{type_id}",
                "WeatherStationId": station, "ObservationTypeId": type_id,
                "ObservationTimestamp": row["Timestamp"], "Value": row[field],
            })

    legacy_forecasts = {
        (row["WeatherStationId"], row["ValidDate"], int(row["LeadDays"])): row
        for row in extension_forecasts
    }
    station_ids = {row["WeatherStationId"] for row in weather_stations}
    expected_hours = {
        (station, _timestamp(datetime.combine(observation_start + timedelta(days=day),
                                              time(hour), tzinfo=timezone.utc)))
        for station in station_ids for day in range(10) for hour in range(24)
    }
    actual_hours = {(row["WeatherStationId"], row["ObservationTimestamp"]) for row in observations}
    if actual_hours != expected_hours or len(observations) != len(expected_hours) * 2:
        raise ValueError("Weather source must have exactly one observation per station and hour")
    expected_forecasts = {
        (station, (end_date - timedelta(days=day)).isoformat(), lead)
        for station in station_ids for day in range(7) for lead in range(1, 4)
    }
    if not expected_forecasts.issubset(legacy_forecasts):
        raise ValueError("Weather source is missing forecasts for the meter-reading week")
    forecast_rng = random.Random(f"{seed}:weather_forecast_measures")
    forecast_measures = []
    meter_start = end_date - timedelta(days=6)
    for day_offset in range(14):
        valid_date = meter_start + timedelta(days=day_offset)
        for station_index in range(1, 4):
            station = f"WX-{station_index:02d}"
            for lead in range(1, 4):
                legacy = legacy_forecasts.get((station, valid_date.isoformat(), lead))
                if legacy:
                    temperature = float(legacy["ForecastMinC"])
                else:
                    temperature = 4.0 - 1.7 * (station_index - 1) + forecast_rng.uniform(-2, 2)
                winds = daily_wind.get((station, valid_date))
                wind = (sum(winds) / len(winds) if winds else 5.0) + forecast_rng.uniform(-0.5, 0.5)
                for type_id, statistic, value in (
                    ("TEMP", "Daily minimum", temperature),
                    ("WIND", "Daily mean", max(0.0, wind)),
                ):
                    forecast_measures.append({
                        "ForecastMeasureId": f"{station}-{valid_date:%Y%m%d}-L{lead}-{type_id}",
                        "WeatherStationId": station, "ObservationTypeId": type_id,
                        "ValidDate": valid_date.isoformat(),
                        "RunDate": (valid_date - timedelta(days=lead)).isoformat(),
                        "LeadDays": str(lead), "Statistic": statistic,
                        "ForecastValue": f"{value:.2f}",
                    })

    return {
        "calendar_dates": generate_calendar(end_date),
        "substations": substations,
        "transformers": transformer_rows,
        "points_of_delivery": points_of_delivery,
        "meters": meters,
        "meter_registers": registers,
        "meter_reading_types": reading_types,
        "reading_statuses": statuses,
        "meter_readings": readings,
        "weather_stations": weather_stations,
        "weather_forecast": forecast_rows,
        "transformer_load": load_rows,
        "weather_observation": weather_rows,
        "observation_types": observation_types,
        "weather_observations": observations,
        "weather_forecast_measures": forecast_measures,
    }


def write_datasets(
    output_dir: Path, seed: int = DEFAULT_SEED, end_date: date = DEFAULT_END_DATE,
    weather_source_dir: Path | None = None, weather_only: bool = False,
    calendar_only: bool = False,
) -> dict[str, int]:
    if weather_only and calendar_only:
        raise ValueError("weather_only and calendar_only are mutually exclusive")
    datasets = ({"calendar_dates": generate_calendar(end_date)} if calendar_only
                else generate_datasets(seed, end_date, weather_source_dir))
    output_dir.mkdir(parents=True, exist_ok=True)
    row_counts: dict[str, int] = {}
    for table_name, fields in TABLE_FIELDS.items():
        if weather_only and table_name not in WEATHER_EXTENSION_TABLES:
            continue
        if calendar_only and table_name != "calendar_dates":
            continue
        rows = datasets[table_name]
        with (output_dir / f"{table_name}.csv").open(
            "w", newline="", encoding="utf-8"
        ) as output_file:
            writer = csv.DictWriter(output_file, fieldnames=fields, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        row_counts[table_name] = len(rows)
    if weather_only or calendar_only:
        return row_counts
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
    parser.add_argument(
        "--weather-source-dir", type=Path,
        help="Use existing weather_observation.csv and weather_forecast.csv for the new weather tables.",
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--weather-only", action="store_true", help="Write only the new weather tables.")
    group.add_argument("--calendar-only", action="store_true", help="Write only the shared calendar.")
    args = parser.parse_args()

    row_counts = write_datasets(
        args.output_dir, args.seed, args.end_date, args.weather_source_dir, args.weather_only,
        args.calendar_only,
    )
    print(f"Wrote GridImpact CSVs to {args.output_dir.resolve()}")
    for table_name, count in row_counts.items():
        print(f"{table_name}: {count:,} rows")


if __name__ == "__main__":
    main()
