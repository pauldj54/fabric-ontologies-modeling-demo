# Fabric IQ ontology data modeling article: draft

Dec 17, 2026 · @Paul Vicente Hernandez Moreno

## The pitch

**Working title:** *Two semantic models, one ontology: modeling a power grid in Fabric IQ*.

This article explains modeling choices through a synthetic grid-impact scenario.
Grid operations owns the `GridAssets` semantic model; meteorology owns
`WeatherConditions`. The intended demonstration generates an ontology from the
first model and adds the second with the ontology agent. It then examines
entities, relationships, namespaces, inheritance, shared properties, and
metrics. Export and a graph query are potential follow-ups, not prerequisites
for the semantic-model demonstration.

**Status:** The repository contains synthetic data generators and local TMDL
definitions, not a deployed ontology, graph, or Turtle export. The workflow,
bindings, metrics, and cross-model answers below are a design and validation
plan, not observed Fabric results. Microsoft documents the generation workflow
in preview; the actual deployment and validation spike still need to be run.

A semantic model is **not required** to create an ontology: entities can also
be modeled and bound directly to supported data sources. Here the two models
are useful because their existing relationships inform generated relationship
types and their DAX measures can surface as linked ontology metrics. An
ontology relationship does not create a Power BI relationship or filter between
the independent models.

## Use case: grid impact explorer

The network contains substations, transformers, delivery points, meters, a
small meter-reading sample, and weather stations and forecasts. A planted
four-day cold snap makes it possible to explore asset risk, impact and weather
together. All data is synthetic; the team ownership described here is a demo
design, not evidence that every source table has an owner column.

For the default generator scenario, TR-007 was commissioned in 1981 and is
rated at 400 kVA. It reaches about 112–118% of rated apparent-power equivalent
on three cold evenings; TR-003 and TR-009 reach about 87–95%. Load is real
power in kW, so the percentage is **100 × LoadKw / (RatedKva × 0.9)**, using the
generator's assumed power factor of 0.9. This is a scenario assumption, not a
measured power factor. The data dictionary describes the default UTC dates and
the differences between generated data and the checked-in weather snapshot.

## Business questions and source contracts

These are **showcase questions**, not claims of successful ontology queries.
Proposed entity and relationship names below are business names to verify after
generation and binding. A metric is a link to the named DAX measure on the
entity generated from its host table; whether a cross-model question can
actually execute with the requested filters must be tested in Fabric.

| Question and intended result | Entities and relationship path | Measures and data sources | Execution and interpretation |
| --- | --- | --- | --- |
| **Impact:** If TR-007 fails, which delivery points and meters depend on it? Return their IDs and a delivery-point count. | `Transformer` → `supplies` → `PointOfDelivery` → `hasMeter` → `Meter` | GridAssets: `Points of Delivery` on `Points of Delivery`, a distinct count of `Delivery Point ID`; `grid.transformers`, `grid.points_of_delivery`, `grid.meters`. | Topology represents potential impact, not an observed outage or switching state. The metric and entity traversal are to be validated; the GQL sketch below needs a separately eligible graph. |
| **Overload:** Which transformers exceeded 80% in the last 24 hours, and how many delivery points depend on each? Return peak percentage and distinct point count per transformer. | `Transformer` → `PointOfDelivery` | GridAssets: `Points of Delivery`; `grid.transformers.RatedKva` and `grid.points_of_delivery`; Eventhouse `transformer_load` (`TransformerId`, `Timestamp`, `LoadKw`). | No overload DAX measure exists. Join by transformer ID using an explicit supported integration/query; select a specified UTC as-of time and `[as-of − 24h, as-of)`, then take the maximum 100 × `LoadKw / (RatedKva × 0.9)`. The model Date table does not filter Eventhouse. |
| **Coincidence:** Did TR-007's overload coincide with a cold snap at its nearest station? Return peak load and observed temperature for matching intervals. | `Transformer` ← `hasTransformer` ← `Substation` → `nearestTo` → `WeatherStation` | `grid.transformers`, `grid.substations` and `weather.weather_stations` provide IDs and rating; Eventhouse `transformer_load` and `weather_observation` provide timestamps, load and `TempC`. No existing DAX measure calculates coincidence. | Match the station key and the 15-minute load sample to the hourly observation in `[hour, hour + 1 hour)` UTC. Define the overload and cold thresholds explicitly; temporal coincidence does not establish cause. An explicit cross-source query/integration is required. |
| **Replacement candidates:** Among overloaded transformers, which are older than 40 years? Return transformer IDs, age context and delivery-point counts. | `Transformer` → `PointOfDelivery` | GridAssets: `Transformers Older Than 40 Years` on `Transformers`, `Points of Delivery` on `Points of Delivery`; `grid.transformers` and `grid.points_of_delivery`; Eventhouse `transformer_load` for overload. | The age measure counts distinct transformers with nonblank commissioning dates strictly before `EDATE(TODAY(), -480)`; exactly 40 years is excluded. It uses today's date, not the selected scenario date. Combine a per-transformer commissioning-date test with the overload calculation above; the count measure alone is not a list. A recommendation needs more criteria than age and overload. |
| **Forecast risk:** Which transformers have a nearest station forecasting below −8 °C in the next three valid days, and how many delivery points depend on each? | `Transformer` ← `Substation` → `nearestTo` → `WeatherStation` ← `forecastFor` ← `WeatherForecast`; `Transformer` → `PointOfDelivery` | WeatherConditions: `Forecast Minimum (°C)` on `Weather Forecast`, minimum of `ForecastMinC` from `weather.weather_forecast`; GridAssets: `Points of Delivery` and `grid.substations`, `grid.transformers`, `grid.points_of_delivery`; `weather.weather_stations`. | Specify the UTC as-of/run date, three valid dates and lead-time selection; filter each station's forecast rows before applying the threshold. This is a cold-risk indicator, not an overload prediction. Test propagation across `nearestTo` and both model metrics; there is no cross-model Power BI relationship. |
| **Forecast accuracy:** On the cold-snap days, how far off was the two-day forecast at TR-007's nearest station? Return signed error in °C, with valid dates and station. | `Transformer` ← `Substation` → `nearestTo` → `WeatherStation` ← `forecastFor` ← `WeatherForecast` | WeatherConditions: `Signed Forecast Error (°C)` on `Weather Forecast`, mean `ForecastMinC` minus `ObservedMinC` in `weather.weather_forecast`; grid topology and `weather.weather_stations` identify the station. | Lead 2 is enforced and intersected with existing filters. Positive means warmer than observed; opposite errors can cancel. Verify cross-model filtering. `ObservedMinC` is a daily minimum derived from hourly weather, not a live Eventhouse query. |
| **Forecast coverage:** Which station has the largest forecast error, and which substations and transformers depend on its weather forecast? | `WeatherForecast` → `WeatherStation` ← `nearestTo` ← `Substation` → `Transformer` | WeatherConditions: `Forecast Error (°C)` from `weather.weather_forecast` and `weather.weather_stations`; GridAssets: `grid.substations` and `grid.transformers`. | Choose a valid-date range and a lead time, rank stations by mean absolute error, and list the mapped assets. Station proximity is a modeling association, not proof of operational forecast usage; validate the cross-model path. |
| **Meter consumption:** How much interval energy did the sampled meters behind each transformer record on a UTC day? Return kWh and identify the sampled registers. | `Transformer` → `PointOfDelivery` → `Meter` → `MeterRegister` → `MeterReading` | GridAssets: `Interval Energy (kWh)` on `Meter Readings`; `grid.meter_readings`, `grid.meter_registers`, `grid.meters`, `grid.points_of_delivery`, `grid.transformers`, `grid.meter_reading_types`, `grid.reading_statuses`, and `conformed.calendar_dates`. | Sum measured and estimated interval readings only; exclude cumulative snapshots and invalid/missing values. Missing intervals can prevent full reconciliation; snapshots are not additive consumption. Date follows interval **start** in UTC, including the interval ending at midnight in the preceding day. Ten sampled meters do not represent all customers or transformer load. Verify ontology metric and relationship bindings. |
| **Cold-day exposure:** How many station-days below −10 °C occurred at each station serving a substation? | `Substation` → `nearestTo` → `WeatherStation` ← `WeatherForecast` | WeatherConditions: `Cold Days` on `Weather Forecast`, counting distinct station/valid-date pairs from `weather.weather_forecast.ObservedMinC`; `grid.substations` and `weather.weather_stations` provide the link. | Set a valid-date range; repeated forecast lead times must not multiply station-days. Check station filtering across models. A station shared by substations is the same station-day, not independent weather evidence. |

`WeatherConditions` also includes typed `weather.weather_observations` and
`weather.weather_forecast_measures`, with `weather.observation_types` for
units. They are separate from the legacy forecast measure source above. Filter
by observation type before interpreting values: temperature and wind cannot be
aggregated together. Forecasts are at station, valid date, lead time and model
grain; `Date` filters valid dates and `Run Date` filters run dates. A rolling
24-hour window is not a calendar day. All stored series and day boundaries are
UTC, with no business-local or daylight-saving conversion.

## Data sources and provenance

The complete table schemas, default row counts and generation commands are in
the [data dictionary](gridimpact-data-dictionary.md); the complete model
definitions and deployment caveats are in the
[semantic-model documentation](../semantic-models/README.md).

| Source | What it contains and how it is used |
| --- | --- |
| Lakehouse `grid` | Eight tables: substations, transformers, points of delivery, meters, meter registers, meter readings, meter reading types and reading statuses. GridAssets reads these in Direct Lake. |
| Lakehouse `weather` | Five tables: weather stations, the legacy daily forecast, observation types, typed weather observations and typed forecast measures. WeatherConditions reads these in Direct Lake. |
| Lakehouse `conformed.calendar_dates` | One physical calendar, represented by GridAssets `Date` and WeatherConditions `Date` and `Run Date`. These are independent model tables, not cross-model filters. |
| Eventhouse `transformer_load` | The original 15-minute `LoadKw` series; excluded from both semantic models. |
| Eventhouse `weather_observation` | The original hourly `TempC` and `WindSpeedMs` series; excluded from both semantic models. |

The Lakehouse `weather.weather_observations` is a **typed projection** of the
weather samples in `data/weather-workspace-source/weather_observation.csv`,
not independent measurements or a live link to Eventhouse. The checked-in
weather extension and forecast measures use that workspace snapshot; it can
differ from a newly generated default scenario. The legacy
`weather.weather_forecast` contains daily observed minima derived from the
hourly series used to produce that forecast dataset. Do not assume separately
loaded snapshots match: verify their provenance and values in the target
workspace. The loader's full run creates the original Lakehouse tables and
Eventhouse series; its separate `--weather-only` workflow creates the three
weather extension tables. Neither creates the semantic models or ontology.

## Two semantic models, one intended ontology

The two owner-specific models use the same physical Lakehouse but remain
independent. They share the physical calendar, represented by separate model
tables. Counts below are **model tables**, not a promise that every table will
become a usable ontology entity.

| Model | Tables and relationships | Existing measures |
| --- | --- | --- |
| `GridAssets` — grid operations, `grid` namespace | 9 tables, 8 relationships: Substations, Transformers, Points of Delivery, Meters, Meter Registers, Meter Readings, Meter Reading Types, Reading Statuses, Date. | `Installed Capacity (kVA)`, `Points of Delivery`, `Transformers Older Than 40 Years`, `Interval Energy (kWh)` |
| `WeatherConditions` — meteorology, `weather` namespace | 7 tables, 10 relationships: Weather Stations, Weather Forecast, Observation Types, Weather Observations, Weather Forecast Measures, Date, Run Date. The two date roles use the same physical calendar. | `Signed Forecast Error (°C)`, `Forecast Minimum (°C)`, `Forecast Error (°C)`, `Cold Days` |

The four featured measures, their intended home entities, units, filter
semantics, source-based examples and live DAX checks are in the
[model guide](../semantic-models/README.md#ontology-integration-contract).
The other measures remain available, including unsigned forecast MAE and
distinct cold station-days.

The diagrams show the **full checked-in semantic-model table and relationship
scope**. Arrows run from a filtering dimension/parent to its related table;
they are not proposed ontology relationship names or cardinality assertions.

```mermaid
flowchart LR
  S[Substations] --> T[Transformers]
  T --> P[Points of Delivery]
  P --> M[Meters]
  M --> R[Meter Registers]
  R --> MR[Meter Readings]
  RT[Meter Reading Types] --> MR
  RS[Reading Statuses] --> MR
  D[Date: interval start UTC] --> MR
```

```mermaid
flowchart LR
  S[Weather Stations] --> F[Weather Forecast]
  S --> O[Weather Observations]
  S --> FM[Weather Forecast Measures]
  OT[Observation Types] --> O
  OT --> FM
  D[Date: valid / observation date] --> F
  D --> O
  D --> FM
  RD[Run Date] --> F
  RD --> FM
```

The intended ontology path crosses the models using
`Substations[Nearest Weather Station ID]` → `Weather Stations[Weather Station ID]`,
named `nearestTo` from `Substation` to `WeatherStation` in `grid`. It is not a
relationship inside either semantic model. The intended `forecastFor` direction
is `WeatherForecast` → `WeatherStation`; this differs from the weather
diagram's filtering arrow. Namespaces, identity reconciliation, keys,
relationship directions and bindings must be reviewed rather than assumed.

The GridAssets chain is an ontology-oriented topology, not a textbook
analytical star. Substations, transformers, delivery points, meters and
registers each have one row per identified entity; capacity is at transformer
grain and annual energy at delivery-point grain. Meter Readings is a fact
with one row per reading: hourly interval energy or a daily cumulative
snapshot. Reading types, statuses and Date are lookup tables. Keeping these
entities separate makes the topology visible but requires filters to traverse
the chain; a flattened analytical star would make different trade-offs.

The model's single-direction relationships let a transformer selection
restrict downstream interval readings. A register or reading selection, or a
Date, status or reading-type selection, does not automatically filter back to
transformer capacity or delivery-point counts. The meter-consumption question
uses the downstream path; it does not justify blanket bidirectional filters.
Questions starting downstream and asking for upstream assets need an explicit,
validated calculation or query. Ontology relationship traversal and
cross-model filtering are separate capabilities to validate, not automatic
Power BI filter propagation. The [model guide](../semantic-models/README.md#post-deployment-checks)
provides contrasting DAX cases, expected source-data results, and the live
validation limitation.

For the planned metering
inheritance demonstration, `MeterReading` is a base type with
`IntervalMeterReading` and `AccumulationMeterReading` subclasses. Both derive
from one reading table with a type discriminator; bind each subtype to suitable
filtered source data and validate keys and counts. Inherited properties do not
inherit bindings or ordinary relationships. Separately, `Equipment` may be a
base for `Transformer` and `Meter`; shared `Owner` or `LastInspectionDate`
properties need actual compatible source columns and per-entity bindings. The
checked-in transformer and meter tables do not themselves contain `Owner`.

## Generation, binding and the preview spike

The [documented generation workflow](https://learn.microsoft.com/en-us/fabric/iq/ontology/how-to-generate-from-semantic-models)
creates a new ontology from a semantic model, mapping tables to entity types,
columns to properties, model relationships to relationship types and DAX
measures to metrics. The metrics remain linked to the source model, not copied
DAX; their host entity corresponds to the table hosting the measure. Review
keys, bind relationship types and add time-series bindings manually. Adding a
second model to an existing ontology is documented through the ontology agent.
The [metrics documentation](https://learn.microsoft.com/en-us/fabric/iq/ontology/how-to-use-metrics)
also describes refresh and permissions for resolving DAX.

For this demo, deploy both Direct Lake models outside My workspace, generate
from GridAssets, then ask the ontology agent in Act mode to add
WeatherConditions while preserving existing entities and reconciling shared
calendar concepts. Review the proposed changes before relying on them. Read
and Build permissions are required for each model. Check the
[troubleshooting guidance](https://learn.microsoft.com/en-us/fabric/iq/ontology/resources-troubleshooting)
for model visibility, Direct Lake and backing-workspace access requirements.

```text
Use the GridAssets and WeatherConditions semantic models in this workspace.
Preserve the existing GridAssets entities and relationships. Add the
WeatherConditions entities and measures, reconcile the shared calendar
carefully, and do not create unintended duplicate entities. Propose nearestTo
from Substation to WeatherStation using the station key. Summarize entity,
relationship, metric and binding changes for review.
```

The prompt is untested. In the target workspace, verify model refresh and
representative DAX results first; then inspect the ontology's generated entity
keys, metric host and source, relationship bindings, the two date roles,
duplicate entities, and the `nearestTo` binding. Test the business questions,
including propagation of station and date filters across models, and compare
results with the underlying data. Check inheritance and subtype bindings
separately. Adding Eventhouse time-series bindings and cross-source execution
also require testing; semantic-model calendars do not filter Eventhouse.

Record the ontology and model IDs, generation date, source modes and actual
results in the target workspace. In particular:

1. Inspect both entity bindings and metric source model/table for all four
   featured measures, including whether the agent preserved the first model.
   Verify entity keys and bind model-derived relationship types, then inspect
   `nearestTo` direction, keys, binding and sample matching IDs.
2. Inventory generated `Date`, `Run Date`, reading and weather fact entities
   and their bindings before and after the second model is added. There is no
   measure-only table here. Do not rely on hiding tables to suppress entities;
   hidden-table behavior and calendar reconciliation are **unverified**. Do
   not delete entities needed for metrics or relationships without retesting.
3. Run the [source-based DAX checks](../semantic-models/README.md#post-deployment-checks)
   and compare each available ontology metric in matching contexts. Test an
   actual cross-model question separately; neither the model relationship nor
   a graph sketch proves a metric accepts cross-domain filters.
4. Inspect graph projection's eligible/ineligible list for generated entities
   and relationships and record reasons. Separately attempt Eventhouse
   time-series bindings on `Transformer` (`TransformerId`, `Timestamp`,
   `LoadKw`) and `WeatherStation` (`WeatherStationId`, `Timestamp`, `TempC`,
   `WindSpeedMs`); verify matching static keys, timestamps and sample values.
   Check eligibility again after adding each binding, including multi-source
   entities. Capture the precise UI message if blocked; do not claim success
   or substitute a different design without stating the limitation.

**Validation status:** No authenticated Fabric workspace or deployed ontology
was available for this repository change. Two-model generation, the named
entity/metric mappings, `nearestTo`, hidden-table effects, metric evaluation,
Eventhouse bindings and multi-source eligibility are **unverified**, not
observed product failures. The source checks are local calculations only.

**Known graph limitation:** Microsoft's
[graph documentation](https://learn.microsoft.com/en-us/fabric/iq/ontology/how-to-use-ontology-graph)
explicitly says entities bound to semantic models are unsupported for graph
projection; only eligible Lakehouse or mirrored-database Delta bindings are
supported, and multiple backing tables are ineligible. A separate
Lakehouse-bound graph design is therefore a possible follow-up, not a proven
fallback or evidence that the two-model metric demonstration works in a graph.
The [known data-agent issue](https://learn.microsoft.com/en-us/fabric/iq/ontology/resources-troubleshooting)
also says a data agent does not work with an ontology using semantic-model
bindings. Neither limitation is a result observed in this workspace.

## Optional graph sketch

If a separately validated Lakehouse-bound projection includes the required
entities and relationships, this untested GQL sketch expresses the impact
path. It does not evaluate a semantic-model metric. Verify eligibility, actual
keys, labels, namespace prefixes and syntax before presenting it as working:

```gql
MATCH (t:Transformer WHERE t.AssetId = 'TR-007')-[:supplies]->(p:PointOfDelivery)-[:hasMeter]->(m:Meter)
RETURN t.AssetId AS transformer, p.PodId AS pointOfDelivery, m.AssetId AS meter
LIMIT 200
```

## Article outline and follow-ups

1. Introduce the grid-impact questions and their source contracts.
2. Show the two full model scopes, owners, date roles and data provenance.
3. Generate from GridAssets and add WeatherConditions; inspect metrics and
   manually review keys and bindings, including `nearestTo`.
4. Explain entity identity, inheritance and shared-property choices, including
   the distinction between meter readings and Eventhouse telemetry.
5. Demonstrate only questions whose results and filter propagation have been
   validated; explain the explicit Eventhouse integration and power factor.
6. Describe preview limitations and, if validated separately, explore a
   Lakehouse-bound graph or ontology export to Turtle.

A later article can explore the ontology agent, rules, data-agent integration
once the known issue is resolved, import/export, or Eventhouse dashboards. A
Turtle export and a working graph are planned artifacts, not files currently in
this repository. Recheck preview documentation and record actual test results
before publication.
