# GridImpact semantic models

This folder contains the Fabric item definitions for two Direct Lake semantic
models:

| Model | Lakehouse tables | Model relationships | Ontology namespace |
| --- | --- | --- | --- |
| `GridAssets` | `grid.substations`, `grid.transformers`, `grid.points_of_delivery`, `grid.meters`, `grid.meter_registers`, `grid.meter_readings`, `grid.meter_reading_types`, `grid.reading_statuses`, `conformed.calendar_dates` | Substations → Transformers → Points of Delivery → Meters → Registers → Readings; reading type, status, and Date → Readings | `grid` |
| `WeatherConditions` | `weather.weather_stations`, `weather.weather_forecast`, `weather.observation_types`, `weather.weather_observations`, `weather.weather_forecast_measures`, `conformed.calendar_dates` | Stations and Observation Types → Observations and Forecast Measures; Stations → Weather Forecast; Date and Run Date → forecast facts | `weather` |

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

For an existing deployment, create `conformed.calendar_dates` before deploying these
definitions using the non-destructive calendar-only workflow in the
[repository README](../README.md). Check its coverage against the actual data.
For an existing `dbo` deployment, follow the repository's
[schema migration procedure](../README.md#migrate-an-existing-dbo-deployment):
copy tables before deploying the schema changes, update existing model items
without changing their IDs, and verify refresh and queries before removing
`dbo` sources. Only partition `schemaName` changes are needed; preserve live
lineage tags, measures, relationships, and other metadata. Inventory all models
in the workspace so models not represented in this folder are not missed.

## Ontology integration contract

The article's [business question and source contracts](../docs/Fabric%20IQ%20ontology%20showcase%20article%20draft.md#business-questions-and-source-contracts)
identify the measures, entities, underlying sources, and validation needed for
each example. The ontology is a proposed integration, not a deployed artifact
in this repository. A semantic model is not required to create an ontology.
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

Generation can expose DAX measures as linked ontology metrics, but model
relationships do not automatically become bound ontology relationships. Review
and bind them after generation. Adding both models to an ontology does not
create a Power BI relationship or filter between them. The documented graph
preview does not support projecting entities bound to semantic models; a
separately validated Lakehouse-bound projection would be needed for the graph
example. See the article's preview limitations and validation spike.

## Date strategy

Both models reference the same physical `conformed.calendar_dates` table; their
model copies do not create a cross-model filter or relationship. `Date` is a
marked, continuous calendar. In GridAssets it filters meter readings using the
UTC **date part of Interval Start**; the actual reading and interval timestamps
remain intact. Thus the interval ending at midnight belongs to the previous
day. Cumulative snapshots have no interval start and are not matched to a
calendar date; the interval-energy measure also explicitly excludes them.

In WeatherConditions, `Date` filters forecast **valid dates** and the UTC date
part of observation timestamps. `Run Date` is a second active role over the
same calendar and filters forecast **run dates**. The two slicers can be used
together; observations do not have a run-date role. Forecast run date equals
valid date minus lead days. Do not mix values from observation types with
different units. Cold Days counts distinct station/valid-date pairs, whereas
forecast error is mean absolute error per nonblank forecast row, weighted by
the number of forecast rows in context. Filter to one lead time when comparing
forecast horizons.

The Run Date role uses a separate OneLake expression pointing to the same
Lakehouse, following the [Direct Lake role-playing dimension workaround](https://blog.crossjoin.co.uk/2026/04/05/role-playing-dimensions-in-fabric-direct-lake-semantic-models-revisited/).
Both expressions use the same workspace and Lakehouse parameters. Validate
schema and data refresh in the target Fabric environment.

All stored series timestamps and daily boundaries in this demo are UTC; no
business-local time zone or daylight-saving conversion is applied. If local
reporting is required, define its time zone and daylight-saving policy and
derive a separate local business date upstream rather than relabeling UTC.
For comparing series, use explicit UTC intervals: for example, associate each
15-minute load sample with the hourly observation in the half-open hour
`[hour, hour + 1 hour)`. A rolling last 24 hours is a timestamp window, not a
calendar day. Eventhouse series are not filtered by these model calendars:
cross-source analysis needs an explicit supported query or integration.
There is no separate time-of-day dimension because the current questions do
not require one.

The transformer-age measure uses `TODAY()` as its as-of date, not the selected
calendar date. The GridAssets entity chain represents topology rather than a
pure star schema. For overload examples, the generator assumes power factor
0.9 and divides kW by `rated kVA * 0.9`.

### Post-deployment checks

The local tests do not execute DAX or validate Direct Lake relationships.
After deploying the shared table and both updated models, run queries against
the actual Fabric models. For the default generated dataset, the following
GridAssets query should return **8.972 kWh** and includes the 0.303 kWh
interval ending 2026-12-23 00:00 UTC exactly once:

```dax
EVALUATE
CALCULATETABLE(
    ROW("Interval Energy (kWh)", [Interval Energy (kWh)]),
    'Meter Registers'[Register ID] = "REG-MTR-0001",
    'Date'[Date] = DATE(2026, 12, 22)
)
```

In WeatherConditions, confirm that valid date 2026-12-17 and run date
2026-12-15 select the three station forecasts at lead 2, and that selecting
all lead times does not triple Cold Days:

```dax
EVALUATE
CALCULATETABLE(
    ROW(
        "Forecast Rows", COUNTROWS('Weather Forecast'),
        "Minimum Lead", MIN('Weather Forecast'[Lead Days]),
        "Maximum Lead", MAX('Weather Forecast'[Lead Days]),
        "Cold Station-Days", [Cold Days]
    ),
    'Date'[Date] = DATE(2026, 12, 17),
    'Run Date'[Date] = DATE(2026, 12, 15)
)
```

The expected row count is three, with minimum and maximum lead both two.
Compare the observations and
forecast values against the deployed source before expecting any specific
forecast error; the workspace weather snapshot may differ from locally generated
data. Verify `datePartOnly` relationship behavior, calendar marking, refresh,
and ontology generation with the additional date-role tables.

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
