import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch

from scripts.load_gridimpact_data import (
    Client, FABRIC_API, discover, load_eventhouse, load_lakehouse,
)


class GridImpactLoaderTests(unittest.TestCase):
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

    def test_eventhouse_refuses_to_mix_different_dataset_versions(self):
        client = Client()
        with tempfile.TemporaryDirectory() as temp_dir:
            data_dir = Path(temp_dir)
            (data_dir / "transformer_load.csv").write_text(
                "Timestamp,TransformerId,LoadKw\n2026-12-22T00:00:00Z,TR-007,400\n",
                encoding="utf-8",
            )
            with patch.object(client, "kql", side_effect=[
                {},
                {"Tables": [{"Rows": [["ingest-by:gridimpact-another-file-0"]]}]},
            ]) as kql:
                with self.assertRaisesRegex(RuntimeError, "refusing to append"):
                    load_eventhouse(
                        client,
                        {"id": "database", "properties": {"queryServiceUri": "https://example"}},
                        data_dir,
                        {"transformer_load": 1},
                    )
                self.assertEqual(kql.call_count, 2)


if __name__ == "__main__":
    unittest.main()
