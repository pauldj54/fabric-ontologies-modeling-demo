"""Copy dbo Delta tables to domain schemas, then explicitly clean up after cutover.

Run as a module. Pause all table writers until both phases have completed.
"""

from __future__ import annotations

import argparse
import inspect
import json
from pathlib import Path

from scripts.load_gridimpact_data import Client, discover, run_spark


def migration_schema(table: str) -> str:
    return "weather" if table in {"weather_stations", "weather_forecast"} else "grid"


def identifier(*parts: str) -> str:
    return ".".join("`" + part.replace("`", "``") + "`" for part in parts)


def snapshot(spark, name: str) -> dict:
    detail = spark.sql("DESCRIBE DETAIL " + name).first().asDict()
    if detail["format"] != "delta":
        raise RuntimeError("Only Delta tables can be migrated: " + name)
    version = spark.sql("DESCRIBE HISTORY " + name + " LIMIT 1").first()["version"]
    frame = spark.table(name)
    return {
        "id": detail["id"],
        "location": detail["location"],
        "version": version,
        "schema": frame.schema.json(),
        "rows": frame.count(),
        "partitions": detail["partitionColumns"],
        "properties": detail["properties"],
    }


def verify_copy(spark, source: str, target: str) -> None:
    original = spark.table(source)
    copied = spark.table(target)
    if (original.schema != copied.schema
            or original.exceptAll(copied).limit(1).count()
            or copied.exceptAll(original).limit(1).count()):
        raise RuntimeError("Destination differs; refusing to replace or drop " + source)
    left = snapshot(spark, source)
    right = snapshot(spark, target)
    if any(left[key] != right[key] for key in ("partitions", "properties")):
        raise RuntimeError("Destination table metadata differs: " + target)
    if left["id"] == right["id"] or left["location"] == right["location"]:
        raise RuntimeError("Source and destination must have independent storage: " + target)


def prepare(spark) -> list[dict]:
    tables = spark.sql("SHOW TABLES IN dbo").collect()
    entries = []
    for row in tables:
        if row["isTemporary"]:
            continue
        table = row["tableName"]
        source = identifier("dbo", table)
        schema = migration_schema(table)
        target = identifier(schema, table)
        original = snapshot(spark, source)
        if spark.catalog.tableExists(target):
            verify_copy(spark, source, target)
        entries.append({
            "table": table, "target_schema": schema, "source": original,
        })

    # Preflight every conflict before creating or copying any table.
    for schema in ("grid", "weather"):
        spark.sql("CREATE SCHEMA IF NOT EXISTS " + identifier(schema))
    for entry in entries:
        source = identifier("dbo", entry["table"])
        target = identifier(entry["target_schema"], entry["table"])
        if snapshot(spark, source) != entry["source"]:
            raise RuntimeError("Source changed during migration: " + source)
        if not spark.catalog.tableExists(target):
            writer = spark.table(source).write.format("delta").mode("errorifexists")
            if entry["source"]["partitions"]:
                writer = writer.partitionBy(*entry["source"]["partitions"])
            writer.saveAsTable(target)
            properties = entry["source"]["properties"]
            if properties:
                def literal(value):
                    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"

                settings = ", ".join(
                    literal(key) + "=" + literal(value)
                    for key, value in properties.items()
                )
                spark.sql("ALTER TABLE " + target + " SET TBLPROPERTIES (" + settings + ")")
        verify_copy(spark, source, target)
        if snapshot(spark, source) != entry["source"]:
            raise RuntimeError("Source changed during migration: " + source)
        entry["destination"] = snapshot(spark, target)
    return entries


def cleanup(spark, entries: list[dict]) -> list[str]:
    if len({entry["table"] for entry in entries}) != len(entries):
        raise ValueError("Duplicate tables in migration manifest")
    remaining = []
    # Validate the entire cutover before issuing the first DROP.
    for entry in entries:
        table = entry["table"]
        if entry["target_schema"] != migration_schema(table):
            raise ValueError("Unexpected destination in migration manifest: " + table)
        source = identifier("dbo", table)
        target = identifier(entry["target_schema"], table)
        if snapshot(spark, target) != entry["destination"]:
            raise RuntimeError("Destination changed since prepare: " + target)
        if spark.catalog.tableExists(source):
            if snapshot(spark, source) != entry["source"]:
                raise RuntimeError("Source changed since prepare: " + source)
            verify_copy(spark, source, target)
            remaining.append((source, entry))
    for source, entry in remaining:
        if snapshot(spark, source) != entry["source"]:
            raise RuntimeError("Source changed before cleanup: " + source)
        spark.sql("DROP TABLE " + source)
    return [source for source, _ in remaining]


def spark_code(action: str, entries: list[dict] | None = None) -> str:
    functions = (migration_schema, identifier, snapshot, verify_copy, prepare, cleanup)
    code = "import json\n"
    code += "\n\n".join(inspect.getsource(function) for function in functions)
    if action == "prepare":
        code += "\nresult = prepare(spark)\n"
    elif action == "cleanup":
        code += f"\nresult = cleanup(spark, {entries!r})\n"
    else:
        raise ValueError("Unknown migration action: " + action)
    return code + "print('GRIDIMPACT_RESULT=' + json.dumps(result, sort_keys=True))\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "cleanup"))
    parser.add_argument("--workspace-id", required=True)
    parser.add_argument("--lakehouse", default="GridImpactLakehouse")
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument(
        "--downstream-verified", action="store_true",
        help="Attest that all affected workspace consumers were rewired and queried successfully.",
    )
    args = parser.parse_args()
    manifest = None
    if args.action == "prepare":
        if args.manifest.exists():
            parser.error("Manifest already exists; use it for cleanup, not a new inventory.")
        if not args.manifest.parent.is_dir():
            parser.error("Manifest parent directory must already exist.")
    else:
        if not args.downstream_verified:
            parser.error("Cleanup requires --downstream-verified after the consumer cutover.")
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        if manifest["workspace_id"] != args.workspace_id:
            parser.error("Manifest belongs to another workspace.")
    client = Client()
    workspace = client.fabric("GET", f"workspaces/{args.workspace_id}")
    capacity = workspace.get("capacityId")
    capacities = client.fabric("GET", "capacities")["value"]
    if not any(item["id"] == capacity and item["state"] == "Active" for item in capacities):
        raise RuntimeError("Workspace must have an active capacity.")
    lakehouse = discover(client, args.workspace_id, "lakehouses", args.lakehouse)
    if manifest and manifest["lakehouse_id"] != lakehouse["id"]:
        parser.error("Manifest belongs to another lakehouse.")
    output = run_spark(
        client, args.workspace_id, lakehouse,
        spark_code(args.action, manifest["tables"] if manifest else None),
    )
    results = [line.removeprefix("GRIDIMPACT_RESULT=")
               for line in output.splitlines() if line.startswith("GRIDIMPACT_RESULT=")]
    if len(results) != 1:
        raise RuntimeError("Spark did not return one migration result; inspect the run before retrying.")
    result = json.loads(results[0])
    if args.action == "prepare":
        with args.manifest.open("x", encoding="utf-8") as file:
            json.dump({
                "workspace_id": args.workspace_id, "lakehouse_id": lakehouse["id"],
                "tables": result,
            }, file, indent=2)
        print(f"Copied and verified {len(result)} tables. Sources retained; manifest: {args.manifest}")
    else:
        print(f"Removed {len(result)} verified source tables; dbo schema retained.")


if __name__ == "__main__":
    main()
