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


def upload_csvs(client: Client, files_path: str, data_dir: Path) -> dict[str, int]:
    storage = "https://storage.azure.com"
    storage_headers = {"x-ms-version": "2021-06-08"}
    counts = {}
    for table, fields in TABLE_FIELDS.items():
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
    for table in TABLE_FIELDS:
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
) -> None:
    base = (
        f"workspaces/{workspace_id}/lakehouses/{lakehouse['id']}"
        "/livyapi/versions/2023-12-01/sessions"
    )
    existing = client.fabric("GET", base)
    if any(session["state"] not in {"dead", "killed", "success", "error"}
           for session in existing.get("sessions", [])):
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

        source_root = (
            f"abfss://{workspace_id}@onelake.dfs.fabric.microsoft.com/"
            f"{lakehouse['id']}/Files/gridimpact"
        )
        code = (
            "import json\n"
            f"schemas = {MASTER_SCHEMAS!r}\n"
            f"expected = {counts!r}\n"
            "frames = {}\n"
            "results = {}\n"
            "for table, schema in schemas.items():\n"
            f"    source = {source_root!r} + '/' + table + '.csv'\n"
            "    frame = (spark.read.option('header', True).option('mode', 'FAILFAST')"
            ".schema(schema).csv(source))\n"
            "    assert frame.count() == expected[table], table\n"
            "    frames[table] = frame\n"
            "for table, frame in frames.items():\n"
            "    (frame.write.format('delta').mode('overwrite')"
            ".option('overwriteSchema', 'true').saveAsTable('dbo.' + table))\n"
            "    results[table] = spark.table('dbo.' + table).count()\n"
            "    assert results[table] == expected[table], table\n"
            "    assert frame.exceptAll(spark.table('dbo.' + table)).count() == 0, table\n"
            "print(json.dumps(results, sort_keys=True))\n"
        )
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
        print(output.get("data", {}).get("text/plain", output), flush=True)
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
    args = parser.parse_args()
    client = Client()
    lakehouse = discover(client, args.workspace_id, "lakehouses", args.lakehouse)
    database = discover(client, args.workspace_id, "kqlDatabases", args.database)
    counts = upload_csvs(client, lakehouse["properties"]["oneLakeFilesPath"], args.data_dir)
    if not args.skip_lakehouse:
        load_lakehouse(client, args.workspace_id, lakehouse, counts)
    load_eventhouse(client, database, args.data_dir, counts)


if __name__ == "__main__":
    main()
