import csv
import re
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MODEL_ROOT = ROOT / "semantic-models"
CALENDAR_COLUMNS = {"Date", "Year", "Quarter", "MonthNumber", "Month", "Day", "WeekdayNumber", "Weekday"}
MODEL_TABLES = {
    "GridAssets": {
        "Date": CALENDAR_COLUMNS,
        "Substations": {
            "SubstationId", "Name", "Latitude", "Longitude", "Owner",
            "NearestWeatherStationId", "LastInspectionDate",
        },
        "Transformers": {
            "AssetId", "RatedKva", "CommissioningDate", "SubstationId",
            "Manufacturer", "LastInspectionDate",
        },
        "Points of Delivery": {"PodId", "TransformerId", "Segment", "AnnualKwh"},
        "Meters": {
            "AssetId", "PodId", "Type", "CommissioningDate", "Manufacturer",
            "LastInspectionDate",
        },
        "Meter Registers": {"RegisterId", "MeterId", "Quantity", "Multiplier"},
        "Meter Reading Types": {"ReadingTypeId", "Description", "Unit"},
        "Reading Statuses": {"StatusId", "Description"},
        "Meter Readings": {
            "ReadingId", "RegisterId", "ReadingTypeId", "StatusId", "ReadingTimestamp",
            "ValueKwh", "IntervalStart", "IntervalEnd",
        },
    },
    "WeatherConditions": {
        "Date": CALENDAR_COLUMNS,
        "Run Date": CALENDAR_COLUMNS,
        "Weather Stations": {
            "WeatherStationId", "Name", "Latitude", "Longitude", "ElevationM",
            "ClimateZoneCode", "Owner", "LastInspectionDate",
        },
        "Weather Forecast": {
            "ForecastId", "WeatherStationId", "ValidDate", "LeadDays", "RunDate",
            "ModelName", "ForecastMinC", "ObservedMinC",
        },
        "Observation Types": {"ObservationTypeId", "Name", "Unit"},
        "Weather Observations": {
            "ObservationId", "WeatherStationId", "ObservationTypeId", "ObservationTimestamp", "Value",
        },
        "Weather Forecast Measures": {
            "ForecastMeasureId", "WeatherStationId", "ObservationTypeId", "ValidDate", "RunDate",
            "LeadDays", "Statistic", "ForecastValue",
        },
    },
}
MODEL_MEASURES = {
    "GridAssets": {
        "Installed Capacity (kVA)",
        "Transformers Older Than 40 Years",
        "Points of Delivery",
        "Interval Energy (kWh)",
    },
    "WeatherConditions": {
        "Forecast Minimum (°C)",
        "Forecast Error (°C)",
        "Signed Forecast Error (°C)",
        "Cold Days",
    },
}
MODEL_RELATIONSHIPS = {
    "GridAssets": (
        ("Transformers.'Substation ID'", "Substations.'Substation ID'"),
        ("'Points of Delivery'.'Transformer ID'", "Transformers.'Asset ID'"),
        ("Meters.'Delivery Point ID'", "'Points of Delivery'.'Delivery Point ID'"),
        ("'Meter Registers'.'Meter ID'", "Meters.'Meter ID'"),
        ("'Meter Readings'.'Register ID'", "'Meter Registers'.'Register ID'"),
        ("'Meter Readings'.'Reading Type ID'", "'Meter Reading Types'.'Reading Type ID'"),
        ("'Meter Readings'.'Status ID'", "'Reading Statuses'.'Status ID'"),
        ("'Meter Readings'.'Interval Start'", "Date.Date"),
    ),
    "WeatherConditions": (
        ("'Weather Forecast'.'Weather Station ID'", "'Weather Stations'.'Weather Station ID'"),
        ("'Weather Observations'.'Weather Station ID'", "'Weather Stations'.'Weather Station ID'"),
        ("'Weather Observations'.'Observation Type ID'", "'Observation Types'.'Observation Type ID'"),
        ("'Weather Forecast Measures'.'Weather Station ID'", "'Weather Stations'.'Weather Station ID'"),
        ("'Weather Forecast Measures'.'Observation Type ID'", "'Observation Types'.'Observation Type ID'"),
        ("'Weather Forecast'.'Valid Date'", "Date.Date"),
        ("'Weather Forecast'.'Run Date'", "'Run Date'.Date"),
        ("'Weather Forecast Measures'.'Valid Date'", "Date.Date"),
        ("'Weather Forecast Measures'.'Run Date'", "'Run Date'.Date"),
        ("'Weather Observations'.'Observation Timestamp'", "Date.Date"),
    ),
}


class SemanticModelDefinitionTests(unittest.TestCase):
    def model_path(self, name):
        return MODEL_ROOT / f"{name}.SemanticModel" / "definition"

    def test_models_have_exact_direct_lake_table_and_column_coverage(self):
        for model_name, tables in MODEL_TABLES.items():
            with self.subTest(model=model_name):
                definition = self.model_path(model_name)
                actual_files = {path.stem for path in (definition / "tables").glob("*.tmdl")}
                self.assertEqual(actual_files, set(tables))

                for table_name, expected_columns in tables.items():
                    path = definition / "tables" / f"{table_name}.tmdl"
                    content = path.read_text(encoding="utf-8")
                    self.assertIn(f"table {table_name if ' ' not in table_name else repr(table_name)}", content)
                    self.assertRegex(content, r"(?m)^\s*mode: directLake$")
                    schema = ("conformed" if table_name in {"Date", "Run Date"} else
                              "weather" if model_name == "WeatherConditions" else "grid")
                    self.assertRegex(content, rf"(?m)^\s*schemaName: {schema}$")
                    self.assertRegex(content, r"(?m)^\s*expressionSource:")
                    actual_columns = set(re.findall(r"(?m)^\s*sourceColumn: (\S+)\s*$", content))
                    self.assertEqual(actual_columns, expected_columns)

    def test_models_reference_all_tables(self):
        for model_name, tables in MODEL_TABLES.items():
            content = (self.model_path(model_name) / "model.tmdl").read_text(encoding="utf-8")
            for table_name in tables:
                name = repr(table_name) if " " in table_name else table_name
                self.assertIn(f"ref table {name}", content)

    def test_models_include_required_measures_with_format_strings(self):
        for model_name, measures in MODEL_MEASURES.items():
            with self.subTest(model=model_name):
                contents = "\n".join(
                    path.read_text(encoding="utf-8")
                    for path in (self.model_path(model_name) / "tables").glob("*.tmdl")
                )
                for measure in measures:
                    with self.subTest(measure=measure):
                        self.assertIn(f"measure '{measure}'", contents)
                measure_blocks = re.findall(
                    r"(?ms)^\s*measure .+?(?=^\s*(?:measure|column|partition)\b|\Z)",
                    contents,
                )
                self.assertEqual(len(measure_blocks), len(measures))
                self.assertTrue(all("formatString:" in block for block in measure_blocks))

    def test_multiline_measure_expressions_use_tmdl_code_fences(self):
        cases = {
            "GridAssets": (
                "Transformers",
                "Transformers Older Than 40 Years",
            ),
            "WeatherConditions": (
                "Weather Forecast",
                "Forecast Error (°C)",
                "Signed Forecast Error (°C)",
                "Cold Days",
            ),
        }
        for model_name, (table_name, *measures) in cases.items():
            content = (
                self.model_path(model_name) / "tables" / f"{table_name}.tmdl"
            ).read_text(encoding="utf-8")
            for measure in measures:
                with self.subTest(model=model_name, measure=measure):
                    self.assertIn(f"measure '{measure}' = ```", content)
        weather = (
            self.model_path("WeatherConditions")
            / "tables"
            / "Weather Forecast.tmdl"
        ).read_text(encoding="utf-8")
        self.assertIn("COALESCE(", weather)

    def test_interval_energy_excludes_snapshots_and_unusable_values(self):
        readings = (
            self.model_path("GridAssets") / "tables" / "Meter Readings.tmdl"
        ).read_text(encoding="utf-8")
        self.assertIn("measure 'Interval Energy (kWh)' = ```", readings)
        self.assertIn('[Reading Type ID] = "INTERVAL"', readings)
        self.assertIn('[Status ID] IN { "M", "E" }', readings)

    def test_transformer_age_excludes_missing_dates_and_uses_strict_current_cutoff(self):
        transformers = (
            self.model_path("GridAssets") / "tables" / "Transformers.tmdl"
        ).read_text(encoding="utf-8")
        measure = transformers.split("measure 'Transformers Older Than 40 Years'", 1)[1].split(
            "\n\tcolumn ", 1
        )[0]
        self.assertIn("NOT ISBLANK(Transformers[Commissioning Date])", measure)
        self.assertIn("&& Transformers[Commissioning Date] < EDATE(TODAY(), -480)", measure)
        self.assertIn("DISTINCTCOUNT(Transformers[Asset ID])", measure)

    def test_calendar_relationships_use_date_part_for_timestamps(self):
        for model, relationship in (
            ("GridAssets", "Meter Readings to Date"),
            ("WeatherConditions", "Weather Observations to Date"),
        ):
            content = (self.model_path(model) / "relationships.tmdl").read_text(encoding="utf-8")
            block = content.split(f"relationship '{relationship}'", 1)[1].split("\nrelationship ", 1)[0]
            self.assertIn("joinOnDateBehavior: datePartOnly", block)
        for model in MODEL_TABLES:
            for table in ({"Date", "Run Date"} if model == "WeatherConditions" else {"Date"}):
                content = (self.model_path(model) / "tables" / f"{table}.tmdl").read_text(encoding="utf-8")
                self.assertIn("\tdataCategory: Time", content)
                self.assertRegex(content, r"(?m)^\s*isKey$")

    def test_run_date_role_uses_separate_onelake_expression(self):
        definition = self.model_path("WeatherConditions")
        role = (definition / "tables" / "Run Date.tmdl").read_text(encoding="utf-8")
        expressions = (definition / "expressions.tmdl").read_text(encoding="utf-8")
        self.assertIn("expressionSource: 'WeatherConditions Run Date Lakehouse'", role)
        self.assertIn("changedProperty = Name", role)
        self.assertIn("expression 'WeatherConditions Run Date Lakehouse'", expressions)
        self.assertIn('entityName: calendar_dates', role)

    def test_forecast_error_requires_both_observed_and_forecast_values(self):
        content = (self.model_path("WeatherConditions") / "tables" / "Weather Forecast.tmdl").read_text(encoding="utf-8")
        self.assertIn("NOT ISBLANK('Weather Forecast'[Forecast Minimum Value (°C)])", content)
        self.assertIn("NOT ISBLANK('Weather Forecast'[Observed Minimum (°C)])", content)

    def test_showcase_measure_definitions_and_source_examples(self):
        grid = self.model_path("GridAssets") / "tables"
        transformers = (grid / "Transformers.tmdl").read_text(encoding="utf-8")
        points = (grid / "Points of Delivery.tmdl").read_text(encoding="utf-8")
        weather = (self.model_path("WeatherConditions") / "tables" / "Weather Forecast.tmdl").read_text(encoding="utf-8")
        self.assertIn("measure 'Installed Capacity (kVA)' = SUM(Transformers[Rated Capacity (kVA)])", transformers)
        self.assertIn("measure 'Points of Delivery' = DISTINCTCOUNT('Points of Delivery'[Delivery Point ID])", points)
        signed = weather.split("measure 'Signed Forecast Error (°C)'", 1)[1].split("\n\tmeasure ", 1)[0]
        self.assertIn("KEEPFILTERS('Weather Forecast'[Lead Days] = 2)", signed)
        self.assertIn("NOT ISBLANK('Weather Forecast'[Forecast Minimum Value (°C)])", signed)
        self.assertIn("NOT ISBLANK('Weather Forecast'[Observed Minimum (°C)])", signed)
        self.assertRegex(signed, r"\[Forecast Minimum Value \(°C\)\]\s*-\s*'Weather Forecast'\[Observed Minimum \(°C\)\]")
        self.assertIn("AVERAGEX(", signed)
        self.assertNotIn("ABS(", signed)

        source = ROOT / "data" / "generated" / "gridimpact"
        with (source / "transformers.csv").open(newline="", encoding="utf-8") as file:
            assets = list(csv.DictReader(file))
        with (source / "points_of_delivery.csv").open(newline="", encoding="utf-8") as file:
            deliveries = list(csv.DictReader(file))
        self.assertEqual(sum(int(row["RatedKva"]) for row in assets), 4240)
        self.assertEqual(len({row["PodId"] for row in deliveries}), 1000)
        self.assertEqual(sum(int(row["RatedKva"]) for row in assets if row["AssetId"] == "TR-007"), 400)
        self.assertEqual(len({row["PodId"] for row in deliveries if row["TransformerId"] == "TR-007"}), 100)
        cutoff = date(1986, 12, 22)
        self.assertEqual(sum(bool(row["CommissioningDate"]) and date.fromisoformat(row["CommissioningDate"]) < cutoff for row in assets), 3)
        self.assertEqual([d is not None and d < cutoff for d in (date(1986, 12, 21), cutoff, date(1986, 12, 23), None)], [True, False, False, False])

        for forecast_path in (source / "weather_forecast.csv", ROOT / "data" / "weather-workspace-source" / "weather_forecast.csv"):
            with forecast_path.open(newline="", encoding="utf-8") as file:
                forecasts = list(csv.DictReader(file))
            selected = [row for row in forecasts if row["ValidDate"] == "2026-12-17" and row["LeadDays"] == "2"]
            errors = {row["WeatherStationId"]: Decimal(row["ForecastMinC"]) - Decimal(row["ObservedMinC"]) for row in selected}
            self.assertEqual(errors, {"WX-01": Decimal("4.34"), "WX-02": Decimal("4.32"), "WX-03": Decimal("4.40")})
            self.assertTrue(all(row["RunDate"] == "2026-12-15" for row in selected))
            self.assertEqual(len(selected), 3)

    def test_relationships_use_the_expected_many_to_one_keys(self):
        for model_name, relationships in MODEL_RELATIONSHIPS.items():
            with self.subTest(model=model_name):
                content = (self.model_path(model_name) / "relationships.tmdl").read_text(
                    encoding="utf-8"
                )
                actual = tuple(
                    (from_column, to_column)
                    for from_column, to_column in re.findall(
                        r"(?m)^\s*fromColumn: (.+)\n\s*toColumn: (.+)$", content
                    )
                )
                self.assertEqual(actual, relationships)
                blocks = re.split(r"(?m)^relationship ", content)[1:]
                self.assertEqual(len(blocks), len(relationships))
                for block in blocks:
                    self.assertEqual(block.count("crossFilteringBehavior: oneDirection"), 1)
                    self.assertNotIn("isActive: false", block)

    def test_direct_lake_parameters_are_required_and_eventhouse_tables_are_excluded(self):
        all_tmdl = "\n".join(
            path.read_text(encoding="utf-8")
            for path in MODEL_ROOT.glob("*.SemanticModel/definition/**/*.tmdl")
        )
        for parameter in ("Workspace ID", "Lakehouse ID"):
            self.assertRegex(all_tmdl, rf"expression '{parameter}' = \"[0-9a-f-]+\"")
            self.assertIn("IsParameterQueryRequired=true", all_tmdl)
        for eventhouse_table in ("transformer_load", "weather_observation"):
            self.assertNotRegex(all_tmdl, rf"(?m)^\s*entityName: {eventhouse_table}\s*$")
        self.assertEqual(len(MODEL_TABLES["GridAssets"]), 9)
        self.assertEqual(len(MODEL_TABLES["WeatherConditions"]), 7)


if __name__ == "__main__":
    unittest.main()
