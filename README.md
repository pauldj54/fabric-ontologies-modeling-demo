# Fabric ontologies modeling demo

Synthetic topology and time-series data for the GridImpact Fabric IQ ontology
showcase. See [the data dictionary](docs/gridimpact-data-dictionary.md) for
schemas, units, relationships, and the planted cold-snap scenario.

Generate the eight dataset CSVs and a legacy compatibility CSV locally
(Python 3.10+, no extra packages):

```powershell
python scripts\generate_gridimpact_data.py
python -m unittest discover -s tests -v
```

After signing into Azure CLI with access to the Fabric workspace, stage the CSVs
in OneLake, create the six Lakehouse Delta tables through Spark, and ingest the
two Eventhouse tables:

```powershell
python -m scripts.load_gridimpact_data --workspace-id dba2ed84-46d3-49fa-a3b5-c2b58a7dc552
```

The loader discovers existing items named `GridImpactLakehouse` and
`GridImpactEventhouse` (the KQL database) in that workspace. Override their names
with `--lakehouse` and `--database`. It uses your Azure CLI session; credentials
are never written to files. Master data uses explicit Spark types in the `dbo`
schema. The temporary Livy session is stopped after the load.

Each run replaces the contents and schema of the six named demo Lakehouse tables
and replaces the two generated Eventhouse tables after staging. It also refreshes
the legacy `weather_temperature` table for existing consumers. **Do not use these
names for other data:** reloading replaces their contents. An interrupted run can
leave a mixture of versions across tables; rerun the full command to reconcile
them. Do not run multiple loads concurrently. Use `--skip-lakehouse` only to
resume after a Lakehouse load completed with the same CSVs.

This is a small demo load, not a production ingestion pipeline. The loader does
not create Fabric workspace ontologies, semantic models, dashboards, or
scheduled jobs.

## Semantic models

Two Fabric semantic model item definitions are maintained in
[`semantic-models`](semantic-models/README.md): `GridAssets` and
`WeatherConditions`. They are Direct Lake models over the six Lakehouse Delta
tables. The `Workspace ID` and `Lakehouse ID` parameters are set to the demo
workspace and `GridImpactLakehouse` item; change them when deploying elsewhere.
The Eventhouse series are intentionally excluded.
