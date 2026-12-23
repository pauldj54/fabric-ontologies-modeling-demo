import copy
import io
import json
import re
import unittest
from collections import Counter
from contextlib import redirect_stdout
from unittest.mock import patch

from scripts.migrate_gridimpact_schemas import cleanup, identifier, main, prepare, spark_code


class Row(dict):
    def asDict(self):
        return dict(self)


class Schema:
    def __init__(self, value):
        self.value = value

    def json(self):
        return json.dumps(self.value)

    def __eq__(self, other):
        return self.value == other.value


class Frame:
    def __init__(self, rows, schema=None, spark=None):
        self.rows = rows
        self.schema = Schema(schema)
        self.spark = spark

    def first(self):
        return self.rows[0]

    def collect(self):
        return self.rows

    def count(self):
        return len(self.rows)

    def exceptAll(self, other):
        difference = Counter(self.rows) - Counter(other.rows)
        return Frame(list(difference.elements()))

    def limit(self, number):
        return Frame(self.rows[:number])

    @property
    def write(self):
        return Writer(self)


class Writer:
    def __init__(self, frame):
        self.frame = frame
        self.partitions = []

    def format(self, value):
        return self

    def mode(self, value):
        return self

    def partitionBy(self, *columns):
        self.partitions = list(columns)
        return self

    def saveAsTable(self, name):
        spark = self.frame.spark
        if name in spark.tables:
            raise RuntimeError("Table already exists: " + name)
        spark.add(name, self.frame.rows, self.frame.schema.value, self.partitions)


class Spark:
    def __init__(self):
        self.tables = {}
        self.catalog = self
        self.commands = []
        self.counter = 0

    def add(self, name, rows=(1, 1, 2), schema="value INT", partitions=None):
        self.counter += 1
        self.tables[name] = {
            "rows": list(rows), "schema": schema, "version": 0,
            "id": str(self.counter), "location": "Tables/" + str(self.counter),
            "format": "delta", "partitionColumns": partitions or [], "properties": {},
        }

    def tableExists(self, name):
        return name in self.tables

    def table(self, name):
        table = self.tables[name]
        return Frame(table["rows"], table["schema"], self)

    def sql(self, command):
        self.commands.append(command)
        if command == "SHOW TABLES IN dbo":
            return Frame([
                Row(tableName=parts[1].replace("``", "`"), isTemporary=False)
                for name in self.tables
                if (parts := re.findall(r"`((?:``|[^`])*)`", name))[0] == "dbo"
            ])
        if command.startswith("DESCRIBE DETAIL "):
            return Frame([Row(self.tables[command.removeprefix("DESCRIBE DETAIL ")])])
        if command.startswith("DESCRIBE HISTORY "):
            name = command.removeprefix("DESCRIBE HISTORY ").removesuffix(" LIMIT 1")
            return Frame([Row(version=self.tables[name]["version"])])
        if command.startswith("CREATE SCHEMA "):
            return Frame([])
        if command.startswith("ALTER TABLE "):
            name, settings = command.removeprefix("ALTER TABLE ").split(" SET TBLPROPERTIES (")
            self.tables[name]["properties"].update(dict(re.findall(r"'([^']*)'='([^']*)'", settings)))
            self.tables[name]["version"] += 1
            return Frame([])
        if command.startswith("DROP TABLE "):
            del self.tables[command.removeprefix("DROP TABLE ")]
            return Frame([])
        raise AssertionError("Unexpected SQL: " + command)


class SchemaMigrationTests(unittest.TestCase):
    def setUp(self):
        self.spark = Spark()
        for table in ("substations", "weather_forecast", "weather_stations", "other`table"):
            self.spark.add(identifier("dbo", table))
        self.spark.add(identifier("weather", "observation_types"), rows=(9,))

    def test_prepare_copies_every_dbo_table_and_preserves_existing_weather(self):
        original_weather = copy.deepcopy(self.spark.tables["`weather`.`observation_types`"])
        entries = prepare(self.spark)
        self.assertEqual(len(entries), 4)
        self.assertEqual(
            {(entry["table"], entry["target_schema"]) for entry in entries},
            {("substations", "grid"), ("weather_forecast", "weather"),
             ("weather_stations", "weather"), ("other`table", "grid")},
        )
        self.assertEqual(self.spark.tables["`weather`.`observation_types`"], original_weather)
        for entry in entries:
            self.assertIn(identifier("dbo", entry["table"]), self.spark.tables)
            self.assertEqual(entry["source"]["rows"], entry["destination"]["rows"])
        self.assertFalse(any(command.startswith("DROP ") for command in self.spark.commands))

    def test_only_the_two_explicit_weather_exceptions_leave_dbo_for_weather(self):
        self.spark.add("`dbo`.`observation_types`")
        entries = prepare(self.spark)
        self.assertIn(
            ("observation_types", "grid"),
            {(entry["table"], entry["target_schema"]) for entry in entries},
        )

    def test_partitioning_and_table_properties_survive_copy_and_cleanup(self):
        source = self.spark.tables["`dbo`.`substations`"]
        source["partitionColumns"] = ["value"]
        source["properties"] = {"delta.appendOnly": "true"}
        entries = prepare(self.spark)
        destination = self.spark.tables["`grid`.`substations`"]
        self.assertEqual(destination["partitionColumns"], source["partitionColumns"])
        self.assertEqual(destination["properties"], source["properties"])
        cleanup(self.spark, entries)
        self.assertIn("`grid`.`substations`", self.spark.tables)

    def test_conflict_preflight_rejects_different_duplicate_counts_before_writing(self):
        self.spark.add("`weather`.`weather_forecast`", rows=(1, 2, 2))
        before = copy.deepcopy(self.spark.tables)
        with self.assertRaisesRegex(RuntimeError, "Destination differs"):
            prepare(self.spark)
        self.assertEqual(self.spark.tables, before)
        self.assertFalse(any(command.startswith("CREATE ") for command in self.spark.commands))

    def test_partial_prepare_is_resumable_and_cleanup_leaves_new_tables_alone(self):
        self.spark.add("`grid`.`substations`")
        entries = prepare(self.spark)
        self.spark.add("`dbo`.`created_after_inventory`", rows=(5,))
        self.assertEqual(len(cleanup(self.spark, entries)), 4)
        self.assertEqual(cleanup(self.spark, entries), [])
        self.assertIn("`dbo`.`created_after_inventory`", self.spark.tables)
        self.assertIn("`weather`.`observation_types`", self.spark.tables)
        self.assertFalse(any("DROP SCHEMA" in command for command in self.spark.commands))

    def test_cleanup_preflights_all_sources_and_destinations_before_any_drop(self):
        for side in ("source", "destination"):
            with self.subTest(side=side):
                spark = copy.deepcopy(self.spark)
                entries = prepare(spark)
                entry = entries[-1]
                schema = "dbo" if side == "source" else entry["target_schema"]
                spark.tables[identifier(schema, entry["table"])]["version"] += 1
                with self.assertRaisesRegex(RuntimeError, "changed since prepare"):
                    cleanup(spark, entries)
                self.assertFalse(any(command.startswith("DROP ") for command in spark.commands))

    def test_cleanup_detects_recreated_sources_even_with_identical_data(self):
        entries = prepare(self.spark)
        self.spark.tables["`dbo`.`substations`"]["id"] = "replacement-id"
        with self.assertRaisesRegex(RuntimeError, "Source changed"):
            cleanup(self.spark, entries)

    def test_schema_or_metadata_conflicts_are_not_overwritten(self):
        for change in ({"schema": "value STRING"}, {"partitionColumns": ["value"]},
                       {"properties": {"delta.appendOnly": "true"}},
                       {"id": self.spark.tables["`dbo`.`substations`"]["id"]},
                       {"location": self.spark.tables["`dbo`.`substations`"]["location"]}):
            with self.subTest(change=change):
                spark = copy.deepcopy(self.spark)
                spark.add("`grid`.`substations`")
                spark.tables["`grid`.`substations`"].update(change)
                before = copy.deepcopy(spark.tables)
                with self.assertRaises(RuntimeError):
                    prepare(spark)
                self.assertEqual(spark.tables, before)

    def test_cleanup_rejects_manifest_destination_tampering(self):
        entries = prepare(self.spark)
        entries[0]["target_schema"] = "dbo"
        with self.assertRaisesRegex(ValueError, "Unexpected destination"):
            cleanup(self.spark, entries)

    def test_non_delta_source_fails_before_writes(self):
        self.spark.tables["`dbo`.`substations`"]["format"] = "parquet"
        with self.assertRaisesRegex(RuntimeError, "Only Delta tables"):
            prepare(self.spark)
        self.assertFalse(any(command.startswith("CREATE ") for command in self.spark.commands))

    def test_generated_livy_code_executes_both_phases(self):
        output = io.StringIO()
        with redirect_stdout(output):
            exec(spark_code("prepare"), {"spark": self.spark})
        entries = json.loads(output.getvalue().removeprefix("GRIDIMPACT_RESULT="))
        with redirect_stdout(io.StringIO()):
            exec(spark_code("cleanup", entries), {"spark": self.spark})
        self.assertNotIn("`dbo`.`substations`", self.spark.tables)

    def test_cleanup_requires_explicit_downstream_verification_before_remote_calls(self):
        with patch("sys.argv", [
            "migration", "cleanup", "--workspace-id", "workspace", "--manifest", "manifest.json",
        ]), patch("scripts.migrate_gridimpact_schemas.Client") as client, \
                redirect_stdout(io.StringIO()), patch("sys.stderr", new_callable=io.StringIO):
            with self.assertRaises(SystemExit):
                main()
            client.assert_not_called()


if __name__ == "__main__":
    unittest.main()
