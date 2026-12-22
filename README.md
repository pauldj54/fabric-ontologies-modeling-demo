# Fabric ontologies modeling demo

Synthetic topology and time-series data for the GridImpact Fabric IQ ontology
showcase. See [the data dictionary](docs/gridimpact-data-dictionary.md) for
schemas, units, relationships, and the planted cold-snap scenario.

Generate all seven CSVs locally (Python 3.10+, no extra packages):

```powershell
python scripts\generate_gridimpact_data.py
python -m unittest discover -s tests -v
```

After signing into Azure CLI with access to the Fabric workspace, stage the CSVs
in OneLake, create the five Lakehouse Delta tables through Spark, and ingest the
two Eventhouse tables:

```powershell
python -m scripts.load_gridimpact_data --workspace-id dba2ed84-46d3-49fa-a3b5-c2b58a7dc552
```

The loader discovers existing items named `GridImpactLakehouse` and
`GridImpactEventhouse` (the KQL database) in that workspace. Override their names
with `--lakehouse` and `--database`. It uses your Azure CLI session; credentials
are never written to files. Master data uses explicit Spark types in the `dbo`
schema. The temporary Livy session is stopped after the load.

Lakehouse loading refuses to replace existing tables. On a completed Lakehouse
load, use `--skip-lakehouse` to resume Eventhouse ingestion. Eventhouse batches
carry deterministic ingestion tags, so retrying the same CSVs does not append
duplicates; different CSV contents are a new dataset and require an explicit
reload strategy rather than blindly appending them.

This is a small demo load, not a production ingestion pipeline. No ontology,
semantic model, dashboard, or scheduled jobs are created.
