# Fabric ontologies modeling demo

Synthetic topology and time-series data for the GridImpact Fabric IQ ontology
showcase. See [the data dictionary](docs/gridimpact-data-dictionary.md) for
schemas, units, relationships, and the planted cold-snap scenario.

Generate the sixteen dataset CSVs and a legacy compatibility CSV locally
(Python 3.10+, no extra packages):

```powershell
python scripts\generate_gridimpact_data.py
python -m unittest discover -s tests -v
```

After signing into Azure CLI with access to the Fabric workspace, stage the CSVs
in OneLake, create the eleven Lakehouse Delta tables through Spark, and ingest the
two Eventhouse tables:

```powershell
python -m scripts.load_gridimpact_data --workspace-id dba2ed84-46d3-49fa-a3b5-c2b58a7dc552
```

The loader discovers existing items named `GridImpactLakehouse` and
`GridImpactEventhouse` (the KQL database) in that workspace. Override their names
with `--lakehouse` and `--database`. It uses your Azure CLI session; credentials
are never written to files. Master data uses explicit Spark types: eight grid
tables go to `grid`, `weather_stations` and `weather_forecast` go to
`weather`, and the calendar goes to `conformed`. Schemas are created if needed; no load writes to `dbo`.
The temporary Livy session is stopped after the load.

Each full run replaces the contents and schema of the eleven named demo Lakehouse tables
and replaces the two generated Eventhouse tables after staging. It also refreshes
the legacy `weather_temperature` table for existing consumers. **Do not use these
names for other data:** reloading replaces their contents. An interrupted run can
leave a mixture of versions across tables; rerun the full command to reconcile
them. Do not run multiple loads concurrently. Use `--skip-lakehouse` only to
resume after a Lakehouse load completed with the same CSVs.

To load only the four new metering Lakehouse tables without replacing existing
asset, weather, or Eventhouse data, use `--metering-only`. This still replaces
the four metering tables in `grid` and stages their CSVs under `Files/gridimpact`.

To create the three additional weather tables in the `weather` Lakehouse schema,
use `--weather-only`. It does not replace existing tables: an identical table is
left alone, and a different existing table causes the load to stop.
The checked-in extension uses the deployed weather input snapshot. Regenerate
just those three CSVs without changing existing datasets with:

```powershell
python scripts\generate_gridimpact_data.py --weather-only --weather-source-dir data\weather-workspace-source
```

This is a small demo load, not a production ingestion pipeline. The loader does
not create Fabric workspace ontologies, semantic models, dashboards, or
scheduled jobs.

For an existing deployment, generate and load only the shared calendar without
replacing any existing Lakehouse or Eventhouse data:

```powershell
python scripts\generate_gridimpact_data.py --calendar-only --end-date 2026-12-22
python -m scripts.load_gridimpact_data --workspace-id <workspace-id> --calendar-only
```

Choose an end date matching the deployed data. The scoped loader reuses an
identical `conformed.calendar_dates` table but stops if an existing table differs;
it never silently replaces it. Check the calendar covers the deployed dates
before deploying the updated models. The normal full load does replace it.

## Migrate an existing dbo deployment

The CSV generator is storage-independent; its file names and data contract do
not change. **Do not regenerate or reload data to migrate schemas:** the deployed
weather data may differ from the locally generated snapshot.

Pause all writers and scheduled loads for the entire migration. Inventory the
workspace consumers and back up their definitions, including all semantic models,
notebooks, pipelines, queries, reports, and ontology/graph bindings as applicable.
Use a schema-enabled Lakehouse with active Fabric capacity and Azure CLI access.

First copy and verify **every existing Delta table** in `dbo`, not just the demo
loader's table list. `weather_stations` (the physical name of "weather stations")
and `weather_forecast` go to `weather`; all other names go to `grid`, unchanged.
Choose a new manifest path outside the repository in an existing directory:

```powershell
python -m scripts.migrate_gridimpact_schemas prepare --workspace-id <workspace-id> --manifest C:\migration\gridimpact.json
```

This leaves sources intact, rejects differing destination tables before copying,
and preserves columns, row multiplicity, partitioning, and table properties.
It creates independent Delta tables, not shortcuts; Delta table IDs and history
are not carried over. An identical existing destination is reused. A failed
prepare retains the sources and can be retried if no manifest was produced.
Keep the successful manifest: it records table identities, versions, and metadata
for exactly the original inventory. Never edit it or rerun prepare to widen the
cleanup scope.

Refresh the Lakehouse SQL analytics endpoint metadata and check that the new
schema-qualified tables are queryable there. Spark/OneLake changes may be visible
to Direct Lake before the SQL endpoint has synchronized. Use the endpoint's
Refresh action or the Fabric
[`refreshMetadata` API](https://learn.microsoft.com/rest/api/fabric/sqlendpoint/items/refresh-sql-endpoint-metadata),
wait for completion, and inspect every table status for failures.

Next deploy the updated [semantic model definitions](semantic-models/README.md)
to the **existing model items**, preserving their IDs and any live-only changes.
Inspect every semantic model in the workspace, not only the two checked-in
models. Rewire any additional affected consumers, including direct table/path
bindings in ontologies and graphs. Model-backed bindings can retain their model,
table, and column identities. Refresh/reframe and query all affected models,
check other consumers, and confirm no active consumer still uses the old tables.
Keep writers paused; do not run the loader between prepare and cleanup.

Only after those checks succeed, explicitly attest to the cutover and remove the
old sources:

```powershell
python -m scripts.migrate_gridimpact_schemas cleanup --workspace-id <workspace-id> --manifest C:\migration\gridimpact.json --downstream-verified
```

Cleanup validates all recorded identities/versions and exact source/destination
data before dropping any table. It rejects changes since prepare, leaves any
newly created `dbo` tables alone, retains the `dbo` schema, and can resume after
partial cleanup. It does not discover or certify consumer rewiring for you:
`--downstream-verified` is an operator attestation, not an automatic safety check.
There is no cross-table transaction or writer lock; keeping writers paused is
required. If cutover fails, retain `dbo` and restore consumer definitions from
backup rather than running cleanup. After successful cleanup, refresh SQL
endpoint metadata again to remove stale `dbo` catalog entries, verify consumers
again, and resume writers using the updated loader.

## Semantic models

Two Fabric semantic model item definitions are maintained in
[`semantic-models`](semantic-models/README.md): `GridAssets` and
`WeatherConditions`. They are Direct Lake models over the Lakehouse Delta
tables. The `Workspace ID` and `Lakehouse ID` parameters are set to the demo
workspace and `GridImpactLakehouse` item; change them when deploying elsewhere.
The Eventhouse series are intentionally excluded. The [ontology article draft](docs/Fabric%20IQ%20ontology%20showcase%20article%20draft.md)
maps the proposed business questions to their measures, entities and sources;
the [deployment and source-value checks](semantic-models/README.md#post-deployment-checks)
and [ontology spike](docs/Fabric%20IQ%20ontology%20showcase%20article%20draft.md#generation-binding-and-the-preview-spike)
cover the four featured measures. The ontology and cross-model workflow still
require Fabric validation.

## Agent-ready issue queue

A serial GitHub Actions workflow assigns the oldest open `agent-ready` issue
to Copilot after a PR merges into `main`. Human review and merge are required
before the next issue starts. See [setup, notifications, and recovery](docs/agent-ready-queue.md)
before enabling the queue.
