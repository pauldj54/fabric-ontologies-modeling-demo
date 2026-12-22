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
                "substations": 6,
                "transformers": 10,
                "points_of_delivery": 1000,
                "meters": 1000,
                "weather_stations": 3,
                "weather_forecast": 270,
                "transformer_load": 28800,
                "weather_observation": 2160,
                "weather_temperature": 2160,
            },
        )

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
