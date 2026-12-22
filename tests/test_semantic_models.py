import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MODEL_ROOT = ROOT / "semantic-models"
MODEL_TABLES = {
    "GridAssets": {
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
    ),
    "WeatherConditions": (
        ("'Weather Forecast'.'Weather Station ID'", "'Weather Stations'.'Weather Station ID'"),
        ("'Weather Observations'.'Weather Station ID'", "'Weather Stations'.'Weather Station ID'"),
        ("'Weather Observations'.'Observation Type ID'", "'Observation Types'.'Observation Type ID'"),
        ("'Weather Forecast Measures'.'Weather Station ID'", "'Weather Stations'.'Weather Station ID'"),
        ("'Weather Forecast Measures'.'Observation Type ID'", "'Observation Types'.'Observation Type ID'"),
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
                    schema = "weather" if table_name in {
                        "Observation Types", "Weather Observations", "Weather Forecast Measures"
                    } else "dbo"
                    self.assertRegex(content, rf"(?m)^\s*schemaName: {schema}$")
                    self.assertRegex(content, r"(?m)^\s*expressionSource:")
                    actual_columns = set(re.findall(r"(?m)^\s*sourceColumn: (\S+)\s*$", content))
                    self.assertEqual(actual_columns, expected_columns)

    def test_weather_model_references_all_tables(self):
        content = (self.model_path("WeatherConditions") / "model.tmdl").read_text(encoding="utf-8")
        for table_name in MODEL_TABLES["WeatherConditions"]:
            self.assertIn(f"ref table '{table_name}'", content)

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
                self.assertEqual(content.count("crossFilteringBehavior: oneDirection"), len(relationships))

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
        self.assertEqual(len(MODEL_TABLES["GridAssets"]), 8)
        self.assertEqual(len(MODEL_TABLES["WeatherConditions"]), 5)


if __name__ == "__main__":
    unittest.main()
