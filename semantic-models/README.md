# GridImpact semantic models

This folder contains the Fabric item definitions for two Direct Lake semantic
models:

| Model | Lakehouse tables | Model relationships | Ontology namespace |
| --- | --- | --- | --- |
| `GridAssets` | `grid.substations`, `grid.transformers`, `grid.points_of_delivery`, `grid.meters`, `grid.meter_registers`, `grid.meter_readings`, `grid.meter_reading_types`, `grid.reading_statuses` | Substations → Transformers → Points of Delivery → Meters → Registers → Readings; reading type and status → Readings | `grid` |
| `WeatherConditions` | `weather.weather_stations`, `weather.weather_forecast`, `weather.observation_types`, `weather.weather_observations`, `weather.weather_forecast_measures` | Stations and Observation Types → Observations and Forecast Measures; Stations → existing Weather Forecast | `weather` |

Each model is a Fabric semantic model item folder with TMDL under
`<Name>.SemanticModel/definition`. The definitions are local source artifacts;
they do not create Fabric workspace items or deploy themselves.

## Configure the Direct Lake source

In each model, the `Workspace ID` and `Lakehouse ID` parameters in
`definition/expressions.tmdl` are set to the workspace and
`GridImpactLakehouse` item used for this demo deployment. Change those parameter
values if deploying to another workspace or Lakehouse. The shared Lakehouse
expression builds the OneLake path from those parameters. Deploy the model
definition to a workspace outside My workspace to use it with ontology
generation. No credentials are committed in this repository.

For an existing deployment, follow the repository's
[schema migration procedure](../README.md#migrate-an-existing-dbo-deployment):
copy tables before deploying the schema changes, update existing model items
without changing their IDs, and verify refresh and queries before removing
`dbo` sources. Only partition `schemaName` changes are needed; preserve live
lineage tags, measures, relationships, and other metadata. Inventory all models
in the workspace so models not represented in this folder are not missed.

## Ontology integration contract

The semantic models deliberately do not try to define ontology-only features:

- Assign `Equipment`, `Substation`, `Transformer`, `PointOfDelivery`, and
  `Meter` to the `grid` namespace; assign `WeatherStation` and `WeatherForecast`
  to `weather`.
- Use `Transformer` and `Meter` as descendants of `Equipment`. Reuse `Owner`
  and `Last Inspection Date` as shared ontology properties where applicable.
- Add `nearestTo` from `Substation` to `WeatherStation` in the ontology, using
  `Substations[Nearest Weather Station ID]` as the source key. The key points
  to `Weather Stations[Weather Station ID]`, but the tables are in separate
  semantic models, so this relationship cannot be represented inside either
  model.
- Keep `transformer_load` and the original `weather_observation` in the Eventhouse.
  The new Lakehouse observations are a typed projection of the deployed weather
  samples captured in `data/weather-workspace-source`, not independent measurements.
- Design `MeterReading` as a base entity with `IntervalMeterReading` and
  `AccumulationMeterReading` as subclasses. The semantic model exposes one
  reading table with a type discriminator; it does not encode inheritance.
  Bind and validate each subtype separately using suitable filtered source data.
  Inherited properties do not bring bindings or regular relationships with them.

`Interval Energy (kWh)` sums measured and estimated interval consumption only;
cumulative register snapshots are not additive. Missing or invalid intervals
have no value and may prevent reconciliation with cumulative snapshots.

The new weather facts contain mixed units, so filter by observation type before
interpreting values. The separate legacy forecast table retains its original
measures and data; overlapping temperature forecasts agree with it.

The definitions include the measures requested for ontology metrics. The
forecast error is mean absolute error in Celsius. Cold Days counts distinct
station/date pairs rather than counting the three lead-time forecast rows as
three separate cold days.

## Validation and deployment

Run the repository tests with:

```powershell
python -m unittest discover -s tests -v
```

These tests check the TMDL source-column mappings, Direct Lake table coverage,
relationships, required measures, and exclusion of Eventhouse tables. They do
not validate the model against a live Fabric workspace. After setting the
source parameters and deploying, verify the generated ontology bindings,
materialized graph membership, and the cross-model `nearestTo` relationship in
Fabric IQ.
