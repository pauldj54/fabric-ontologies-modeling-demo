"""Load generated GridImpact CSVs into an existing Fabric Lakehouse and Eventhouse."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import shutil
import subprocess
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

from scripts.generate_gridimpact_data import DEFAULT_OUTPUT_DIR, TABLE_FIELDS


FABRIC_API = "https://api.fabric.microsoft.com/v1"
SKILL_HEADER = {"x-ms-fabric-skill": "e2e-medallion-architecture"}
MASTER_SCHEMAS = {
    "calendar_dates": (
        "Date DATE, Year INT, Quarter INT, MonthNumber INT, Month STRING, "
        "Day INT, WeekdayNumber INT, Weekday STRING"
    ),
    "substations": (
        "SubstationId STRING, Name STRING, Latitude DOUBLE, Longitude DOUBLE, "
        "Owner STRING, NearestWeatherStationId STRING, LastInspectionDate DATE"
    ),
    "transformers": (
        "AssetId STRING, RatedKva INT, CommissioningDate DATE, SubstationId STRING, "
        "Manufacturer STRING, LastInspectionDate DATE"
    ),
    "points_of_delivery": (
        "PodId STRING, TransformerId STRING, Segment STRING, AnnualKwh INT"
    ),
    "meters": (
        "AssetId STRING, PodId STRING, Type STRING, CommissioningDate DATE, "
        "Manufacturer STRING, LastInspectionDate DATE"
    ),
    "meter_registers": "RegisterId STRING, MeterId STRING, Quantity STRING, Multiplier INT",
    "meter_reading_types": "ReadingTypeId STRING, Description STRING, Unit STRING",
    "reading_statuses": "StatusId STRING, Description STRING",
    "meter_readings": (
        "ReadingId STRING, RegisterId STRING, ReadingTypeId STRING, StatusId STRING, "
        "ReadingTimestamp TIMESTAMP, ValueKwh DOUBLE, IntervalStart TIMESTAMP, IntervalEnd TIMESTAMP"
    ),
    "weather_stations": (
        "WeatherStationId STRING, Name STRING, Latitude DOUBLE, Longitude DOUBLE, "
        "ElevationM DOUBLE, ClimateZoneCode STRING, Owner STRING, LastInspectionDate DATE"
    ),
    "weather_forecast": (
        "ForecastId STRING, WeatherStationId STRING, ValidDate DATE, LeadDays INT, "
        "RunDate DATE, ModelName STRING, ForecastMinC DOUBLE, ObservedMinC DOUBLE"
    ),
}
SERIES_SCHEMAS = {
    "transformer_load": "Timestamp:datetime, TransformerId:string, LoadKw:real",
    "weather_observation": (
        "Timestamp:datetime, WeatherStationId:string, TempC:real, WindSpeedMs:real"
    ),
}
METERING_TABLES = (
    "meter_registers", "meter_reading_types", "reading_statuses", "meter_readings",
)
WEATHER_SCHEMAS = {
    "observation_types": "ObservationTypeId STRING, Name STRING, Unit STRING",
    "weather_observations": (
        "ObservationId STRING, WeatherStationId STRING, ObservationTypeId STRING, "
        "ObservationTimestamp TIMESTAMP, Value DOUBLE"
    ),
    "weather_forecast_measures": (
        "ForecastMeasureId STRING, WeatherStationId STRING, ObservationTypeId STRING, "
        "ValidDate DATE, RunDate DATE, LeadDays INT, Statistic STRING, ForecastValue DOUBLE"
    ),
}


def table_schema(table: str) -> str:
    if table == "calendar_dates":
        return "conformed"
    return "weather" if table in WEATHER_SCHEMAS or table in {
        "weather_stations", "weather_forecast",
    } else "grid"


class Client:
    def __init__(self) -> None:
        self.tokens: dict[str, tuple[float, str]] = {}

    def token(self, resource: str) -> str:
        cached = self.tokens.get(resource)
        if cached is None or time.monotonic() - cached[0] > 1800:
            az = shutil.which("az")
            if az is None:
                raise RuntimeError("Azure CLI is required. Install it and run az login first.")
            result = subprocess.run(
                [az, "account", "get-access-token", "--resource", resource,
                 "--query", "accessToken", "--output", "tsv"],
                check=True, capture_output=True, text=True,
            )
            token = result.stdout.strip()
            if not token:
                raise RuntimeError(f"No token returned for {resource}")
            self.tokens[resource] = (time.monotonic(), token)
        return self.tokens[resource][1]

    def request(
        self, method: str, url: str, resource: str, *,
        body: object = None, data: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> dict:
        request_headers = {"Authorization": f"Bearer {self.token(resource)}"}
        if url.startswith(FABRIC_API + "/"):
            request_headers.update(SKILL_HEADER)
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            request_headers["Content-Type"] = "application/json"
        request_headers.update(headers or {})
        request = Request(url, data=data, headers=request_headers, method=method)
        try:
            with urlopen(request, timeout=180) as response:
                content = response.read()
                return json.loads(content) if content else {}
        except HTTPError as error:
            details = error.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"{method} {url}: HTTP {error.code}: {details}") from error

    def fabric(self, method: str, path: str, body: object = None) -> dict:
        return self.request(method, f"{FABRIC_API}/{path}",
                            "https://api.fabric.microsoft.com", body=body)

    def kql(self, cluster: str, database: str, command: str) -> dict:
        endpoint = "mgmt" if command.lstrip().startswith(".") else "query"
        result = self.request(
            "POST", cluster.rstrip("/") + f"/v1/rest/{endpoint}",
            "https://kusto.kusto.windows.net",
            body={"db": database, "csl": command},
        )
        if result.get("error"):
            raise RuntimeError(json.dumps(result["error"]))
        if result.get("Exceptions"):
            raise RuntimeError(json.dumps(result["Exceptions"]))
        return result


def discover(client: Client, workspace_id: str, kind: str, name: str) -> dict:
    path = f"workspaces/{workspace_id}/{kind}"
    matches = []
    while True:
        result = client.fabric("GET", path)
        matches.extend(item for item in result["value"] if item["displayName"] == name)
        token = result.get("continuationToken")
        if not token:
            break
        path = f"workspaces/{workspace_id}/{kind}?continuationToken={quote(token)}"
    if len(matches) != 1:
        raise RuntimeError(f"Expected one {kind} named {name!r}; found {len(matches)}")
    return matches[0]


def upload_csvs(
    client: Client, files_path: str, data_dir: Path,
    tables: tuple[str, ...] | None = None,
) -> dict[str, int]:
    storage = "https://storage.azure.com"
    storage_headers = {"x-ms-version": "2021-06-08"}
    counts = {}
    selected = tables if tables is not None else tuple(MASTER_SCHEMAS) + tuple(SERIES_SCHEMAS)
    for table in selected:
        fields = TABLE_FIELDS[table]
        file_path = data_dir / f"{table}.csv"
        with file_path.open(newline="", encoding="utf-8") as source:
            reader = csv.DictReader(source)
            if reader.fieldnames != list(fields):
                raise ValueError(f"{file_path}: headers do not match the data contract")
            counts[table] = sum(1 for _ in reader)
        if not counts[table]:
            raise ValueError(f"{file_path}: refusing to load an empty dataset")
    for folder in ("gridimpact",):
        client.request("PUT", f"{files_path}/{folder}?resource=directory",
                       storage, data=b"", headers=storage_headers)
    for table in selected:
        file_path = data_dir / f"{table}.csv"
        contents = file_path.read_bytes()
        url = f"{files_path}/gridimpact/{table}.csv"
        client.request("PUT", url + "?resource=file", storage,
                       data=b"", headers=storage_headers)
        client.request("PATCH", url + "?action=append&position=0", storage,
                       data=contents, headers=storage_headers)
        client.request("PATCH", url + f"?action=flush&position={len(contents)}",
                       storage, data=b"", headers=storage_headers)
        print(f"Staged {table}: {counts[table]} rows", flush=True)
    return counts


def load_lakehouse(
    client: Client, workspace_id: str, lakehouse: dict, counts: dict[str, int],
    schemas: dict[str, str] | None = None,
    target_schema: str | None = None,
    preserve_existing: bool = False,
) -> None:
    schemas = MASTER_SCHEMAS if schemas is None else schemas
    source_root = (
        f"abfss://{workspace_id}@onelake.dfs.fabric.microsoft.com/"
        f"{lakehouse['id']}/Files/gridimpact"
    )
    targets = {table: target_schema or table_schema(table) for table in schemas}
    code = (
        "import json\n"
        f"schemas = {schemas!r}\n"
        f"expected = {counts!r}\n"
        f"targets = {targets!r}\n"
        "frames = {}\n"
        "results = {}\n"
        "for table, schema in schemas.items():\n"
        f"    source = {source_root!r} + '/' + table + '.csv'\n"
        "    frame = (spark.read.option('header', True).option('mode', 'FAILFAST')"
        ".schema(schema).csv(source))\n"
        "    assert frame.count() == expected[table], table\n"
        "    frames[table] = frame\n"
        f"preserve_existing = {preserve_existing!r}\n"
        "for schema in sorted(set(targets.values())):\n"
        "    spark.sql('CREATE SCHEMA IF NOT EXISTS ' + schema)\n"
        "for table, frame in frames.items():\n"
        "    name = targets[table] + '.' + table\n"
        "    if preserve_existing and spark.catalog.tableExists(name):\n"
        "        existing = spark.table(name)\n"
        "        if frame.schema != existing.schema or frame.exceptAll(existing).count() or existing.exceptAll(frame).count():\n"
        "            raise RuntimeError('Existing table differs; refusing to replace ' + name)\n"
        "    else:\n"
        "        mode = 'errorifexists' if preserve_existing else 'overwrite'\n"
        "        (frame.write.format('delta').mode(mode)"
        ".option('overwriteSchema', 'true').saveAsTable(name))\n"
        "    results[table] = spark.table(name).count()\n"
        "    assert results[table] == expected[table], table\n"
        "    assert frame.exceptAll(spark.table(name)).count() == 0, table\n"
        "print(json.dumps(results, sort_keys=True))\n"
    )
    run_spark(client, workspace_id, lakehouse, code)


def run_spark(
    client: Client, workspace_id: str, lakehouse: dict, code: str,
) -> str:
    """Run one statement in an exclusive, temporary lakehouse Livy session."""
    base = (
        f"workspaces/{workspace_id}/lakehouses/{lakehouse['id']}"
        "/livyapi/versions/2023-12-01/sessions"
    )
    existing = client.fabric("GET", base)
    sessions = existing.get("sessions", existing.get("items", []))
    if any(session.get("state", session.get("livyState")) not in
           {"dead", "killed", "success", "error"}
           for session in sessions):
        raise RuntimeError("An active Livy session exists; refusing to interrupt it.")
    session = client.fabric("POST", base, {
        "name": "gridimpact-data-load", "kind": "pyspark",
        "driverMemory": "28g", "driverCores": 4,
        "executorMemory": "28g", "executorCores": 4, "numExecutors": 1,
    })
    session_path = f"{base}/{session['id']}"
    print(f"Created Livy session {session['id']}", flush=True)
    try:
        deadline = time.monotonic() + 1800
        while True:
            state = client.fabric("GET", session_path)["state"]
            if state == "idle":
                break
            if state in {"dead", "killed", "success", "error"}:
                raise RuntimeError(f"Livy session terminated: {state}")
            if time.monotonic() > deadline:
                raise TimeoutError("Livy startup exceeded 30 minutes")
            time.sleep(20)

        statement = client.fabric(
            "POST", session_path + "/statements", {"code": code, "kind": "pyspark"}
        )
        statement_path = session_path + f"/statements/{statement['id']}"
        deadline = time.monotonic() + 1800
        while True:
            statement = client.fabric("GET", statement_path)
            if statement["state"] in {"available", "error", "cancelled"}:
                break
            if time.monotonic() > deadline:
                raise TimeoutError("Lakehouse loading exceeded 30 minutes")
            time.sleep(15)
        output = statement.get("output", {})
        if output.get("status") != "ok":
            raise RuntimeError(f"Lakehouse loading failed: {json.dumps(statement)}")
        text = output.get("data", {}).get("text/plain", "")
        print(text or output, flush=True)
        return text
    finally:
        client.fabric("DELETE", session_path)


def load_eventhouse(
    client: Client, database: dict, data_dir: Path, counts: dict[str, int],
) -> None:
    cluster = database["properties"]["queryServiceUri"]
    database_name = database["id"]
    for table, schema in SERIES_SCHEMAS.items():
        contents = (data_dir / f"{table}.csv").read_bytes()
        file_id = hashlib.sha256(contents).hexdigest()[:24]
        staging = f"GridImpactStage_{table}_{file_id}"
        client.kql(cluster, database_name, f".create-merge table {staging} ({schema})")
        mappings = [
            {"column": column, "Properties": {"Ordinal": index}}
            for index, column in enumerate(TABLE_FIELDS[table])
        ]
        client.kql(
            cluster, database_name,
            f".create-or-alter table {staging} ingestion csv mapping 'GridImpactCsv' "
            + "'" + json.dumps(mappings) + "'",
        )
        with (data_dir / f"{table}.csv").open(newline="", encoding="utf-8") as source:
            reader = csv.reader(source)
            next(reader)
            rows = list(reader)
        for offset in range(0, len(rows), 2000):
            batch = io.StringIO(newline="")
            csv.writer(batch, lineterminator="\n").writerows(rows[offset:offset + 2000])
            tag = f"gridimpact-{file_id}-{offset}"
            command = (
                f".ingest inline into table {staging} with (format='csv', "
                "ingestionMappingReference='GridImpactCsv', "
                f"tags='[\"ingest-by:{tag}\"]', ingestIfNotExists='[\"{tag}\"]') <|\n"
                + batch.getvalue()
            )
            client.kql(cluster, database_name, command)
            print(f"Staged {table}: {min(offset + 2000, len(rows))}/{len(rows)}", flush=True)
        result = client.kql(cluster, database_name, f"{staging} | count")
        count = result["Tables"][0]["Rows"][0][0]
        if count != counts[table]:
            raise RuntimeError(f"{staging}: expected {counts[table]} rows, found {count}")
        client.kql(cluster, database_name, f".set-or-replace {table} <| {staging}")
        result = client.kql(cluster, database_name, f"{table} | count")
        count = result["Tables"][0]["Rows"][0][0]
        if count != counts[table]:
            raise RuntimeError(f"{table}: expected {counts[table]} rows, found {count}")
        client.kql(cluster, database_name, f".drop table {staging} ifexists")
        print(f"Verified {table}: {count} rows", flush=True)

    # Keep the original three-column table consistent for existing consumers.
    client.kql(
        cluster, database_name,
        ".set-or-replace weather_temperature <| weather_observation "
        "| project Timestamp, WeatherStationId, TempC",
    )
    result = client.kql(cluster, database_name, "weather_temperature | count")
    count = result["Tables"][0]["Rows"][0][0]
    if count != counts["weather_observation"]:
        raise RuntimeError(
            f"weather_temperature: expected {counts['weather_observation']} rows, found {count}"
        )
    print(f"Verified weather_temperature: {count} rows (compatibility table)", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace-id", required=True)
    parser.add_argument("--lakehouse", default="GridImpactLakehouse")
    parser.add_argument("--database", default="GridImpactEventhouse")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--skip-lakehouse", action="store_true")
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--metering-only", action="store_true",
        help="Replace only the four metering Lakehouse tables; do not load Eventhouse data.",
    )
    group.add_argument(
        "--weather-only", action="store_true",
        help="Create the new weather schema tables without modifying existing data.",
    )
    group.add_argument(
        "--calendar-only", action="store_true",
        help="Create the shared calendar without replacing an existing different table.",
    )
    args = parser.parse_args()
    if (args.metering_only or args.weather_only or args.calendar_only) and args.skip_lakehouse:
        parser.error("Scoped loads cannot be combined with --skip-lakehouse")
    client = Client()
    lakehouse = discover(client, args.workspace_id, "lakehouses", args.lakehouse)
    if args.calendar_only:
        counts = upload_csvs(
            client, lakehouse["properties"]["oneLakeFilesPath"], args.data_dir,
            ("calendar_dates",),
        )
        load_lakehouse(
            client, args.workspace_id, lakehouse, counts,
            {"calendar_dates": MASTER_SCHEMAS["calendar_dates"]},
            preserve_existing=True,
        )
        return
    if args.weather_only:
        counts = upload_csvs(
            client, lakehouse["properties"]["oneLakeFilesPath"], args.data_dir,
            tuple(WEATHER_SCHEMAS),
        )
        load_lakehouse(
            client, args.workspace_id, lakehouse, counts, WEATHER_SCHEMAS,
            target_schema="weather", preserve_existing=True,
        )
        return
    if args.metering_only:
        counts = upload_csvs(
            client, lakehouse["properties"]["oneLakeFilesPath"], args.data_dir, METERING_TABLES,
        )
        load_lakehouse(
            client, args.workspace_id, lakehouse, counts,
            {name: MASTER_SCHEMAS[name] for name in METERING_TABLES},
        )
        return
    database = discover(client, args.workspace_id, "kqlDatabases", args.database)
    counts = upload_csvs(client, lakehouse["properties"]["oneLakeFilesPath"], args.data_dir)
    if not args.skip_lakehouse:
        load_lakehouse(client, args.workspace_id, lakehouse, counts)
    load_eventhouse(client, database, args.data_dir, counts)


if __name__ == "__main__":
    main()
