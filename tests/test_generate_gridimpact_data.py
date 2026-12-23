import csv
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

from scripts.generate_gridimpact_data import (
    COLD_SNAP_TRANSFORMER_RATIOS,
    DEFAULT_END_DATE,
    DEFAULT_SEED,
    TRANSFORMER_POWER_FACTOR,
    write_datasets,
)


class GridImpactDataGeneratorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.TemporaryDirectory()
        cls.output_dir = Path(cls.temp_dir.name) / "gridimpact"
        cls.row_counts = write_datasets(cls.output_dir, DEFAULT_SEED, DEFAULT_END_DATE)

    @classmethod
    def tearDownClass(cls):
        cls.temp_dir.cleanup()

    def read_rows(self, table_name):
        with (self.output_dir / f"{table_name}.csv").open(
            newline="", encoding="utf-8"
        ) as csv_file:
            return list(csv.DictReader(csv_file))

    def test_expected_table_counts_and_sampling_grains(self):
        self.assertEqual(
            self.row_counts,
            {
                "calendar_dates": 21184,
                "substations": 6,
                "transformers": 10,
                "points_of_delivery": 1000,
                "meters": 1000,
                "meter_registers": 10,
                "meter_reading_types": 2,
                "reading_statuses": 4,
                "meter_readings": 1760,
                "weather_stations": 3,
                "weather_forecast": 270,
                "transformer_load": 28800,
                "weather_observation": 2160,
                "observation_types": 2,
                "weather_observations": 1440,
                "weather_forecast_measures": 252,
                "weather_temperature": 2160,
            },
        )

    def test_calendar_covers_full_years_leap_day_and_forecast_horizon(self):
        rows = self.read_rows("calendar_dates")
        days = [date.fromisoformat(row["Date"]) for row in rows]
        self.assertEqual(days[0], date(1970, 1, 1))
        self.assertEqual(days[-1], date(2027, 12, 31))
        self.assertTrue(all(b - a == timedelta(days=1) for a, b in zip(days, days[1:])))
        leap_day = rows[days.index(date(2024, 2, 29))]
        self.assertEqual((leap_day["Month"], leap_day["Weekday"]), ("February", "Thursday"))
        with tempfile.TemporaryDirectory() as output:
            output_dir = Path(output)
            sentinel = output_dir / "meter_readings.csv"
            sentinel.write_text("unchanged", encoding="utf-8")
            counts = write_datasets(output_dir, end_date=date(2026, 12, 31), calendar_only=True)
            self.assertEqual(set(counts), {"calendar_dates"})
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "unchanged")
            with (output_dir / "calendar_dates.csv").open(newline="", encoding="utf-8") as file:
                calendar = list(csv.DictReader(file))
            self.assertEqual(calendar[-1]["Date"], "2028-12-31")

    def test_load_and_weather_sampling_grains(self):
        load_rows = self.read_rows("transformer_load")
        self.assertEqual(
            {row["TransformerId"] for row in load_rows},
            {f"TR-{index:03d}" for index in range(1, 11)},
        )
        self.assertTrue(
            all(
                sum(row["TransformerId"] == transformer_id for row in load_rows) == 30 * 96
                for transformer_id in {row["TransformerId"] for row in load_rows}
            )
        )

        weather_rows = self.read_rows("weather_observation")
        self.assertTrue(
            all(
                sum(row["WeatherStationId"] == station_id for row in weather_rows) == 30 * 24
                for station_id in {row["WeatherStationId"] for row in weather_rows}
            )
        )

    def test_relationships_and_seeded_transformer_details(self):
        substations = self.read_rows("substations")
        transformers = self.read_rows("transformers")
        pods = self.read_rows("points_of_delivery")
        meters = self.read_rows("meters")
        weather_stations = self.read_rows("weather_stations")
        forecasts = self.read_rows("weather_forecast")

        substation_ids = {row["SubstationId"] for row in substations}
        station_ids = {row["WeatherStationId"] for row in weather_stations}
        transformer_ids = {row["AssetId"] for row in transformers}
        pod_ids = {row["PodId"] for row in pods}

        self.assertTrue(all(row["SubstationId"] in substation_ids for row in transformers))
        self.assertTrue(all(row["NearestWeatherStationId"] in station_ids for row in substations))
        self.assertTrue(all(row["TransformerId"] in transformer_ids for row in pods))
        self.assertTrue(all(row["PodId"] in pod_ids for row in meters))
        self.assertEqual(len({row["PodId"] for row in meters}), 1000)
        self.assertTrue(all(row["WeatherStationId"] in station_ids for row in forecasts))
        self.assertEqual(
            {(row["WeatherStationId"], row["ValidDate"], row["LeadDays"]) for row in forecasts},
            {
                (station_id, (DEFAULT_END_DATE - timedelta(days=offset)).isoformat(), str(lead_days))
                for station_id in station_ids
                for offset in range(30)
                for lead_days in (1, 2, 3)
            },
        )
        self.assertTrue(all(row["ElevationM"] and row["ClimateZoneCode"] for row in weather_stations))

        tr_007 = next(row for row in transformers if row["AssetId"] == "TR-007")
        self.assertEqual(tr_007["RatedKva"], "400")
        self.assertEqual(tr_007["CommissioningDate"], "1981-06-15")

    def test_meter_readings_cover_week_and_reconcile_valid_daily_snapshots(self):
        meters = {row["AssetId"]: row for row in self.read_rows("meters")}
        registers = {row["RegisterId"]: row for row in self.read_rows("meter_registers")}
        types = {row["ReadingTypeId"] for row in self.read_rows("meter_reading_types")}
        statuses = {row["StatusId"] for row in self.read_rows("reading_statuses")}
        readings = self.read_rows("meter_readings")
        self.assertEqual(len({row["ReadingId"] for row in readings}), 1760)
        self.assertTrue(all(meters[row["MeterId"]]["Type"] == "smart" for row in registers.values()))
        self.assertTrue(all(row["RegisterId"] in registers for row in readings))
        self.assertTrue(all(row["ReadingTypeId"] in types and row["StatusId"] in statuses for row in readings))
        self.assertEqual({row["StatusId"] for row in readings}, {"M", "E", "I", "N"})

        for register in registers:
            rows = [row for row in readings if row["RegisterId"] == register]
            intervals = [row for row in rows if row["ReadingTypeId"] == "INTERVAL"]
            snapshots = [row for row in rows if row["ReadingTypeId"] == "ACCUMULATION"]
            self.assertEqual(len(intervals), 168)
            self.assertEqual(len(snapshots), 8)
            self.assertEqual(intervals[0]["IntervalStart"][:10],
                             (DEFAULT_END_DATE - timedelta(days=6)).isoformat())
            self.assertEqual(intervals[-1]["IntervalStart"][:10], DEFAULT_END_DATE.isoformat())
            self.assertTrue(all(float(left["ValueKwh"]) < float(right["ValueKwh"])
                                for left, right in zip(snapshots, snapshots[1:])))
            self.assertTrue(all(bool(row["ValueKwh"]) == (row["StatusId"] in {"M", "E"}) for row in intervals))
            for row in intervals:
                start = datetime.fromisoformat(row["IntervalStart"].replace("Z", "+00:00"))
                end = datetime.fromisoformat(row["IntervalEnd"].replace("Z", "+00:00"))
                self.assertEqual(end - start, timedelta(hours=1))
                self.assertEqual(row["ReadingTimestamp"], row["IntervalEnd"])
            for start, end in zip(snapshots, snapshots[1:]):
                daily = [row for row in intervals
                         if start["ReadingTimestamp"] <= row["IntervalStart"] < end["ReadingTimestamp"]]
                self.assertEqual(len(daily), 24)
                if all(row["StatusId"] in {"M", "E"} for row in daily):
                    self.assertAlmostEqual(
                        float(end["ValueKwh"]) - float(start["ValueKwh"]),
                        sum(float(row["ValueKwh"]) for row in daily), places=3,
                    )

    def test_midnight_interval_is_counted_once_on_its_start_date(self):
        readings = self.read_rows("meter_readings")
        selected = [
            row for row in readings
            if row["RegisterId"] == "REG-MTR-0001"
            and row["ReadingTypeId"] == "INTERVAL"
            and row["StatusId"] in {"M", "E"}
            and row["IntervalStart"][:10] == "2026-12-22"
        ]
        midnight = [row for row in selected if row["IntervalEnd"] == "2026-12-23T00:00:00Z"]
        self.assertEqual(len(selected), 24)
        self.assertEqual(len(midnight), 1)
        self.assertEqual(midnight[0]["ValueKwh"], "0.303")
        self.assertAlmostEqual(sum(float(row["ValueKwh"]) for row in selected), 8.972)
        self.assertTrue(all(not row["IntervalStart"] for row in readings
                            if row["ReadingTypeId"] == "ACCUMULATION"))

    def test_documented_topology_filter_examples_match_source_data(self):
        transformers = self.read_rows("transformers")
        points = self.read_rows("points_of_delivery")
        point_transformer = {row["PodId"]: row["TransformerId"] for row in points}
        meter_transformer = {
            row["AssetId"]: point_transformer[row["PodId"]] for row in self.read_rows("meters")
        }
        register_transformer = {
            row["RegisterId"]: meter_transformer[row["MeterId"]]
            for row in self.read_rows("meter_registers")
        }
        readings = [
            row for row in self.read_rows("meter_readings")
            if row["IntervalStart"][:10] == "2026-12-22"
            and row["ReadingTypeId"] == "INTERVAL" and row["StatusId"] in {"M", "E"}
        ]
        register = "REG-MTR-0001"
        self.assertEqual(register_transformer[register], "TR-001")
        for transformer, register_filter, energy, capacity, point_count in (
            (None, None, 107.366, 4240, 1000),
            ("TR-001", None, 8.972, 250, 100),
            (None, register, 8.972, 4240, 1000),
            ("TR-002", register, 0, 630, 100),
        ):
            with self.subTest(transformer=transformer, register=register_filter):
                selected = [
                    row for row in readings
                    if (transformer is None or register_transformer[row["RegisterId"]] == transformer)
                    and (register_filter is None or row["RegisterId"] == register_filter)
                ]
                self.assertAlmostEqual(sum(float(row["ValueKwh"]) for row in selected), energy)
                self.assertEqual(sum(int(row["RatedKva"]) for row in transformers
                                     if transformer is None or row["AssetId"] == transformer), capacity)
                self.assertEqual(sum(transformer is None or row["TransformerId"] == transformer
                                     for row in points), point_count)
                if transformer == "TR-002":
                    self.assertFalse(selected)

    def test_forecast_roles_and_cold_station_day_grain(self):
        forecasts = self.read_rows("weather_forecast")
        valid = [row for row in forecasts if row["ValidDate"] == "2026-12-17"]
        selected = [row for row in valid if row["RunDate"] == "2026-12-15"]
        self.assertEqual(len(valid), 9)
        self.assertEqual(len(selected), 3)
        self.assertTrue(all(row["LeadDays"] == "2" for row in selected))
        cold = {(row["WeatherStationId"], row["ValidDate"]) for row in valid
                if float(row["ObservedMinC"]) < -10}
        cold_lead_two = {(row["WeatherStationId"], row["ValidDate"]) for row in selected
                         if float(row["ObservedMinC"]) < -10}
        self.assertEqual(cold, cold_lead_two)

    def test_forecast_observations_match_hourly_minima_and_cold_snap_error(self):
        observations_by_day = {}
        for row in self.read_rows("weather_observation"):
            timestamp = datetime.fromisoformat(row["Timestamp"].replace("Z", "+00:00"))
            key = (row["WeatherStationId"], timestamp.date().isoformat())
            observations_by_day.setdefault(key, []).append(float(row["TempC"]))
            self.assertGreaterEqual(float(row["WindSpeedMs"]), 0)

        forecasts = self.read_rows("weather_forecast")
        cold_start = DEFAULT_END_DATE - timedelta(days=6)
        two_day_cold_forecasts = []
        for row in forecasts:
            key = (row["WeatherStationId"], row["ValidDate"])
            observed_minimum = min(observations_by_day[key])
            self.assertAlmostEqual(float(row["ObservedMinC"]), observed_minimum, places=2)
            self.assertEqual(
                row["RunDate"],
                (date.fromisoformat(row["ValidDate"]) - timedelta(days=int(row["LeadDays"]))).isoformat(),
            )
            if (
                int(row["LeadDays"]) == 2
                and cold_start <= date.fromisoformat(row["ValidDate"]) < cold_start + timedelta(days=4)
            ):
                two_day_cold_forecasts.append(
                    float(row["ForecastMinC"]) - float(row["ObservedMinC"])
                )

        self.assertEqual(len(two_day_cold_forecasts), 12)
        self.assertTrue(all(4.0 <= error <= 5.0 for error in two_day_cold_forecasts))

    def test_weather_extension_matches_existing_series_and_covers_requested_dates(self):
        observations = self.read_rows("weather_observations")
        forecasts = self.read_rows("weather_forecast_measures")
        source = {
            (row["WeatherStationId"], row["Timestamp"]): row
            for row in self.read_rows("weather_observation")
        }
        legacy = {
            (row["WeatherStationId"], row["ValidDate"], row["LeadDays"]): row
            for row in self.read_rows("weather_forecast")
        }
        types = {row["ObservationTypeId"] for row in self.read_rows("observation_types")}
        stations = {row["WeatherStationId"] for row in self.read_rows("weather_stations")}
        self.assertEqual(types, {"TEMP", "WIND"})
        self.assertEqual(len({row["ObservationId"] for row in observations}), len(observations))
        self.assertEqual(len({row["ForecastMeasureId"] for row in forecasts}), len(forecasts))
        self.assertEqual(min(row["ObservationTimestamp"][:10] for row in observations),
                         (DEFAULT_END_DATE - timedelta(days=9)).isoformat())
        self.assertEqual(max(row["ObservationTimestamp"][:10] for row in observations),
                         DEFAULT_END_DATE.isoformat())
        self.assertEqual({row["ValidDate"] for row in forecasts}, {
            (DEFAULT_END_DATE - timedelta(days=6) + timedelta(days=day)).isoformat()
            for day in range(14)
        })
        for row in observations:
            self.assertIn(row["WeatherStationId"], stations)
            self.assertIn(row["ObservationTypeId"], types)
            original = source[(row["WeatherStationId"], row["ObservationTimestamp"])]
            self.assertEqual(row["Value"], original["TempC" if row["ObservationTypeId"] == "TEMP" else "WindSpeedMs"])
        for row in forecasts:
            self.assertIn(row["WeatherStationId"], stations)
            self.assertIn(row["ObservationTypeId"], types)
            self.assertEqual(
                date.fromisoformat(row["ValidDate"]) - date.fromisoformat(row["RunDate"]),
                timedelta(days=int(row["LeadDays"])),
            )
            key = row["WeatherStationId"], row["ValidDate"], row["LeadDays"]
            if row["ObservationTypeId"] == "TEMP" and key in legacy:
                self.assertEqual(row["ForecastValue"], legacy[key]["ForecastMinC"])

    def test_weather_extension_can_use_existing_workspace_inputs(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "source"
            source.mkdir()
            for name in ("weather_observation", "weather_forecast"):
                (source / f"{name}.csv").write_bytes(
                    (self.output_dir / f"{name}.csv").read_bytes()
                )
            path = source / "weather_forecast.csv"
            with path.open(newline="", encoding="utf-8") as file:
                reader = csv.DictReader(file)
                fields, rows = reader.fieldnames, list(reader)
            target = next(row for row in rows if row["ValidDate"] == DEFAULT_END_DATE.isoformat())
            target["ForecastMinC"] = "123.45"
            with path.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(file, fieldnames=fields, lineterminator="\n")
                writer.writeheader()
                writer.writerows(rows)
            output = Path(temp_dir) / "output"
            write_datasets(output, DEFAULT_SEED, DEFAULT_END_DATE, source)
            with (output / "weather_forecast_measures.csv").open(newline="", encoding="utf-8") as file:
                result = list(csv.DictReader(file))
            matching = next(row for row in result
                            if row["WeatherStationId"] == target["WeatherStationId"]
                            and row["ValidDate"] == target["ValidDate"]
                            and row["LeadDays"] == target["LeadDays"]
                            and row["ObservationTypeId"] == "TEMP")
            self.assertEqual(matching["ForecastValue"], "123.45")

    def test_weather_only_keeps_other_files_and_rejects_incomplete_source(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            output = Path(temp_dir)
            sentinel = output / "weather_forecast.csv"
            sentinel.write_text("unchanged", encoding="utf-8")
            counts = write_datasets(output, DEFAULT_SEED, DEFAULT_END_DATE, weather_only=True)
            self.assertEqual(set(counts), {"observation_types", "weather_observations", "weather_forecast_measures"})
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "unchanged")
            source = output / "source"
            source.mkdir()
            for name in ("weather_observation", "weather_forecast"):
                lines = (self.output_dir / f"{name}.csv").read_text(encoding="utf-8").splitlines()
                (source / f"{name}.csv").write_text(lines[0] + "\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "exactly one observation"):
                write_datasets(output, DEFAULT_SEED, DEFAULT_END_DATE, source, weather_only=True)

    def test_legacy_weather_csv_matches_observation_projection(self):
        observations = self.read_rows("weather_observation")
        legacy = self.read_rows("weather_temperature")
        self.assertEqual(
            legacy,
            [
                {key: row[key] for key in ("Timestamp", "WeatherStationId", "TempC")}
                for row in observations
            ],
        )

    def test_cold_snap_peak_bands_and_dates(self):
        transformers = self.read_rows("transformers")
        rated_kva = {row["AssetId"]: int(row["RatedKva"]) for row in transformers}
        load_rows = self.read_rows("transformer_load")
        cold_start = DEFAULT_END_DATE - timedelta(days=6)

        for transformer_id, expected_daily_ratios in COLD_SNAP_TRANSFORMER_RATIOS.items():
            evening_ratios_by_day = {}
            for row in load_rows:
                if row["TransformerId"] != transformer_id:
                    continue
                timestamp = datetime.fromisoformat(row["Timestamp"].replace("Z", "+00:00"))
                cold_day = (timestamp.date() - cold_start).days
                if 0 <= cold_day < 3 and 17 <= timestamp.hour < 21:
                    ratio = float(row["LoadKw"]) / (
                        rated_kva[transformer_id] * TRANSFORMER_POWER_FACTOR
                    )
                    evening_ratios_by_day.setdefault(cold_day, []).append(ratio)

            self.assertEqual(set(evening_ratios_by_day), {0, 1, 2})
            for cold_day, ratios in evening_ratios_by_day.items():
                expected_ratio = expected_daily_ratios[cold_day]
                lower = 1.1 if transformer_id == "TR-007" else 0.85
                upper = 1.2 if transformer_id == "TR-007" else 0.95
                self.assertGreaterEqual(min(ratios), lower)
                self.assertLessEqual(max(ratios), upper)
                self.assertAlmostEqual(sum(ratios) / len(ratios), expected_ratio, delta=0.01)

    def test_four_day_cold_snap_falls_within_final_week(self):
        cold_start = DEFAULT_END_DATE - timedelta(days=6)
        daily_temperatures = {}
        for row in self.read_rows("weather_observation"):
            timestamp = datetime.fromisoformat(row["Timestamp"].replace("Z", "+00:00"))
            daily_temperatures.setdefault(timestamp.date(), []).append(float(row["TempC"]))

        cold_days = {
            day for day, temperatures in daily_temperatures.items()
            if sum(temperatures) / len(temperatures) < 0
        }
        self.assertEqual(
            cold_days,
            {cold_start + timedelta(days=offset) for offset in range(4)},
        )

    def test_cold_snap_populates_the_cold_days_metric_threshold(self):
        cold_start = DEFAULT_END_DATE - timedelta(days=6)
        cold_station_days = {
            (row["WeatherStationId"], row["ValidDate"])
            for row in self.read_rows("weather_forecast")
            if float(row["ObservedMinC"]) < -10
        }
        expected_dates = {
            (station_id, (cold_start + timedelta(days=offset)).isoformat())
            for station_id in ("WX-01", "WX-02", "WX-03")
            for offset in range(4)
        }
        self.assertEqual(cold_station_days, expected_dates)

    def test_repeated_generation_is_byte_identical(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            second_dir = Path(temp_dir) / "repeat"
            write_datasets(second_dir, DEFAULT_SEED, DEFAULT_END_DATE)
            for table_name in self.row_counts:
                self.assertEqual(
                    (self.output_dir / f"{table_name}.csv").read_bytes(),
                    (second_dir / f"{table_name}.csv").read_bytes(),
                )

    def test_end_date_is_inclusive_and_customizable(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            custom_end = date(2027, 1, 31)
            output_dir = Path(temp_dir) / "custom"
            write_datasets(output_dir, DEFAULT_SEED, custom_end)
            with (output_dir / "weather_observation.csv").open(
                newline="", encoding="utf-8"
            ) as csv_file:
                rows = list(csv.DictReader(csv_file))
            timestamps = [datetime.fromisoformat(row["Timestamp"].replace("Z", "+00:00")) for row in rows]
            self.assertEqual(min(item.date() for item in timestamps), custom_end - timedelta(days=29))
            self.assertEqual(max(item.date() for item in timestamps), custom_end)


if __name__ == "__main__":
    unittest.main()
