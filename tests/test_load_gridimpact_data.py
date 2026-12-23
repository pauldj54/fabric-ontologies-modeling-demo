import ast
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch

from scripts.load_gridimpact_data import (
    Client, FABRIC_API, MASTER_SCHEMAS, SERIES_SCHEMAS,
    METERING_TABLES, WEATHER_SCHEMAS, discover, load_eventhouse, load_lakehouse, main,
)
from scripts.generate_gridimpact_data import TABLE_FIELDS


class GridImpactLoaderTests(unittest.TestCase):
    def test_load_routes_master_metering_and_weather_tables_to_domain_schemas(self):
        for schemas in (MASTER_SCHEMAS, {name: MASTER_SCHEMAS[name] for name in METERING_TABLES},
                        WEATHER_SCHEMAS):
            with self.subTest(tables=tuple(schemas)), \
                    patch("scripts.load_gridimpact_data.run_spark") as run:
                load_lakehouse(Client(), "workspace", {"id": "lakehouse"}, {}, schemas)
                code = ast.parse(run.call_args.args[3])
                targets = next(ast.literal_eval(node.value) for node in code.body
                               if isinstance(node, ast.Assign)
                               and isinstance(node.targets[0], ast.Name)
                               and node.targets[0].id == "targets")
                for table in schemas:
                    expected = ("conformed" if table == "calendar_dates" else
                                "weather" if table.startswith("weather_") or table == "observation_types" else "grid")
                    self.assertEqual(targets[table], expected)
                self.assertNotIn("dbo", targets.values())

    def test_every_generated_table_has_a_loader_schema(self):
        self.assertEqual(
            set(MASTER_SCHEMAS) | set(SERIES_SCHEMAS) | set(WEATHER_SCHEMAS),
            set(TABLE_FIELDS),
        )

    def test_metering_only_load_does_not_touch_other_tables_or_eventhouse(self):
        lakehouse = {"id": "lakehouse", "properties": {"oneLakeFilesPath": "https://example"}}
        counts = {table: 1 for table in METERING_TABLES}
        with patch("sys.argv", ["load_gridimpact_data", "--workspace-id", "workspace", "--metering-only"]), \
             patch("scripts.load_gridimpact_data.Client"), \
             patch("scripts.load_gridimpact_data.discover", return_value=lakehouse) as discover_item, \
             patch("scripts.load_gridimpact_data.upload_csvs", return_value=counts) as upload, \
             patch("scripts.load_gridimpact_data.load_lakehouse") as load, \
             patch("scripts.load_gridimpact_data.load_eventhouse") as eventhouse:
            main()
            discover_item.assert_called_once()
            self.assertEqual(upload.call_args.args[3], METERING_TABLES)
            self.assertEqual(set(load.call_args.args[4]), set(METERING_TABLES))
            eventhouse.assert_not_called()

    def test_weather_only_is_scoped_and_preserves_existing_tables(self):
        lakehouse = {"id": "lakehouse", "properties": {"oneLakeFilesPath": "https://example"}}
        counts = {table: 1 for table in WEATHER_SCHEMAS}
        with patch("sys.argv", ["load_gridimpact_data", "--workspace-id", "workspace", "--weather-only"]), \
             patch("scripts.load_gridimpact_data.Client"), \
             patch("scripts.load_gridimpact_data.discover", return_value=lakehouse), \
             patch("scripts.load_gridimpact_data.upload_csvs", return_value=counts) as upload, \
             patch("scripts.load_gridimpact_data.load_lakehouse") as load, \
             patch("scripts.load_gridimpact_data.load_eventhouse") as eventhouse:
            main()
            self.assertEqual(upload.call_args.args[3], tuple(WEATHER_SCHEMAS))
            self.assertEqual(load.call_args.args[4], WEATHER_SCHEMAS)
            self.assertEqual(load.call_args.kwargs, {"target_schema": "weather", "preserve_existing": True})
            eventhouse.assert_not_called()

    def test_calendar_only_never_replaces_existing_tables(self):
        lakehouse = {"id": "lakehouse", "properties": {"oneLakeFilesPath": "https://example"}}
        with patch("sys.argv", ["load_gridimpact_data", "--workspace-id", "workspace", "--calendar-only"]), \
             patch("scripts.load_gridimpact_data.Client"), \
             patch("scripts.load_gridimpact_data.discover", return_value=lakehouse), \
             patch("scripts.load_gridimpact_data.upload_csvs", return_value={"calendar_dates": 1}) as upload, \
             patch("scripts.load_gridimpact_data.load_lakehouse") as load, \
             patch("scripts.load_gridimpact_data.load_eventhouse") as eventhouse:
            main()
            self.assertEqual(upload.call_args.args[3], ("calendar_dates",))
            self.assertEqual(load.call_args.args[4], {"calendar_dates": MASTER_SCHEMAS["calendar_dates"]})
            self.assertEqual(load.call_args.kwargs, {"preserve_existing": True})
            eventhouse.assert_not_called()

    def test_kql_uses_query_endpoint_only_for_queries(self):
        client = Client()
        with patch.object(client, "request", return_value={"Tables": []}) as request:
            client.kql("https://example.kusto.fabric.microsoft.com", "demo", ".show tables")
            self.assertTrue(request.call_args.args[1].endswith("/mgmt"))
            client.kql("https://example.kusto.fabric.microsoft.com", "demo", "readings | count")
            self.assertTrue(request.call_args.args[1].endswith("/query"))

    def test_fabric_requests_include_skill_header(self):
        client = Client()
        with patch.object(client, "token", return_value="not-a-real-token"):
            with patch("scripts.load_gridimpact_data.urlopen") as open_url:
                open_url.return_value.__enter__.return_value.read.return_value = b"{}"
                client.fabric("GET", "workspaces/demo")
                request = open_url.call_args.args[0]
                self.assertEqual(request.full_url, FABRIC_API + "/workspaces/demo")
                self.assertEqual(
                    request.get_header("X-ms-fabric-skill"), "e2e-medallion-architecture"
                )

    def test_discovery_follows_pagination_and_rejects_ambiguous_names(self):
        client = Client()
        with patch.object(client, "fabric", side_effect=[
            {"value": [], "continuationToken": "next page"},
            {"value": [{"id": "lakehouse-id", "displayName": "demo"}]},
        ]) as fabric:
            result = discover(client, "workspace", "lakehouses", "demo")
            self.assertEqual(result["id"], "lakehouse-id")
            self.assertIn("continuationToken=next%20page", fabric.call_args.args[1])

        with patch.object(client, "fabric", return_value={
            "value": [
                {"id": "first", "displayName": "demo"},
                {"id": "second", "displayName": "demo"},
            ]
        }):
            with self.assertRaisesRegex(RuntimeError, "found 2"):
                discover(client, "workspace", "lakehouses", "demo")

    def test_kql_surfaces_service_errors(self):
        client = Client()
        error = {"error": {"message": "Permission denied"}}
        with patch.object(client, "request", return_value=error):
            with self.assertRaisesRegex(RuntimeError, "Permission denied"):
                client.kql("https://example.kusto.fabric.microsoft.com", "demo", ".show tables")

    def test_spark_statement_specifies_language_and_session_is_stopped_on_failure(self):
        client = Client()
        with patch.object(client, "fabric", side_effect=[
            {"sessions": []},
            {"id": "test-session"},
            {"state": "idle"},
            {"id": 0},
            {"state": "available", "output": {"status": "error", "evalue": "Spark failed"}},
            {},
        ]) as fabric:
            with self.assertRaisesRegex(RuntimeError, "Spark failed"):
                load_lakehouse(client, "workspace", {"id": "lakehouse"}, {})
            statement_call = fabric.call_args_list[3]
            self.assertEqual(statement_call.args[2]["kind"], "pyspark")
            self.assertEqual(fabric.call_args.args[0], "DELETE")
            self.assertTrue(fabric.call_args.args[1].endswith("/test-session"))

    def test_livy_item_listing_blocks_concurrent_session(self):
        client = Client()
        with patch.object(client, "fabric", return_value={"items": [{"livyState": "idle"}]}) as fabric:
            with self.assertRaisesRegex(RuntimeError, "active Livy session"):
                load_lakehouse(client, "workspace", {"id": "lakehouse"}, {})
            fabric.assert_called_once()

    def test_eventhouse_stages_before_replacing_and_refreshes_compatibility_table(self):
        client = Client()
        with tempfile.TemporaryDirectory() as temp_dir:
            data_dir = Path(temp_dir)
            (data_dir / "transformer_load.csv").write_text(
                "Timestamp,TransformerId,LoadKw\n2026-12-22T00:00:00Z,TR-007,400\n",
                encoding="utf-8",
            )
            (data_dir / "weather_observation.csv").write_text(
                "Timestamp,WeatherStationId,TempC,WindSpeedMs\n"
                "2026-12-22T00:00:00Z,WX-01,-2,3\n",
                encoding="utf-8",
            )
            def response(cluster, database, command):
                if command.endswith("| count"):
                    return {"Tables": [{"Rows": [[1]]}]}
                return {}

            with patch.object(client, "kql", side_effect=response) as kql:
                load_eventhouse(
                    client,
                    {"id": "database", "properties": {"queryServiceUri": "https://example"}},
                    data_dir,
                    {"transformer_load": 1, "weather_observation": 1},
                )
                commands = [call.args[2] for call in kql.call_args_list]
                for table in SERIES_SCHEMAS:
                    replacement = next(i for i, cmd in enumerate(commands)
                                       if cmd.startswith(f".set-or-replace {table} <|"))
                    self.assertIn("| count", commands[replacement - 1])
                    self.assertIn("GridImpactStage_", commands[replacement])
                self.assertTrue(any(
                    cmd.startswith(".set-or-replace weather_temperature <| weather_observation")
                    for cmd in commands
                ))

    def test_eventhouse_does_not_replace_when_staging_count_is_wrong(self):
        client = Client()
        with tempfile.TemporaryDirectory() as temp_dir:
            data_dir = Path(temp_dir)
            (data_dir / "transformer_load.csv").write_text(
                "Timestamp,TransformerId,LoadKw\n2026-12-22T00:00:00Z,TR-007,400\n",
                encoding="utf-8",
            )
            def response(cluster, database, command):
                if command.endswith("| count"):
                    return {"Tables": [{"Rows": [[0]]}]}
                return {}

            with patch.object(client, "kql", side_effect=response) as kql:
                with self.assertRaisesRegex(RuntimeError, "expected 1 rows, found 0"):
                    load_eventhouse(
                        client,
                        {"id": "database", "properties": {"queryServiceUri": "https://example"}},
                        data_dir,
                        {"transformer_load": 1},
                    )
                self.assertFalse(any(
                    call.args[2].startswith(".set-or-replace") for call in kql.call_args_list
                ))


if __name__ == "__main__":
    unittest.main()
