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

`Interval Energy (kWh)` sums measured and estimated interval consumption only
for the sampled meters, not all customers or transformer load. Missing or
invalid intervals are excluded and may prevent full reconciliation with
cumulative snapshots; snapshots are not additive consumption.

For example, consider these hypothetical readings from one sampled register
on a UTC day:

| Reading type | Status | Value (kWh) | Contribution |
| --- | --- | ---: | ---: |
| INTERVAL | M (measured) | 1.0 | 1.0 |
| INTERVAL | E (estimated) | 0.8 | 0.8 |
| INTERVAL | I (invalid) | blank | excluded |
| INTERVAL | N (missing) | blank | excluded |
| ACCUMULATION | M (measured) | 100.0 | excluded |

The interval total is 1.8 kWh, not 101.8 kWh. A missing interval
can also be an absent row; neither it nor an invalid row is imputed.
These example intervals belong to the day of their UTC start, including an
interval ending at midnight the next day. Snapshot values are register states,
not interval consumption.

The new weather facts contain mixed units, so filter by observation type before
interpreting values. The separate legacy forecast table retains its original
measures and data; overlapping temperature forecasts agree with it.

The four showcase measures and their **intended**, not yet verified, ontology
hosts are:

| Model / home table → intended entity | Measure | Grain, filters, unit and limits |
| --- | --- | --- |
| GridAssets / Transformers → `Transformer` | `Installed Capacity (kVA)` | Sum of transformer nameplate kVA in the current upstream asset context; not measured load or kW. |
| GridAssets / Points of Delivery → `PointOfDelivery` | `Points of Delivery` | Distinct delivery-point IDs in context, in points; potential impact, not actual outages. Transformer filters propagate downstream. |
| GridAssets / Transformers → `Transformer` | `Transformers Older Than 40 Years` | Distinct asset IDs with known commissioning dates strictly before `EDATE(TODAY(), -480)`, in transformers; today's evaluation date, not historical Date context. |
| WeatherConditions / Weather Forecast → `WeatherForecast` | `Signed Forecast Error (°C)` | Mean of forecast minimum minus observed daily minimum per nonblank forecast row, restricted to lead 2 days and current station, valid date, run date and model filters. Positive means warmer forecast; opposing errors can cancel. A conflicting lead filter gives BLANK. |

Forecast rows are at station, valid date, lead and model grain. The existing
`Forecast Error (°C)` is instead mean **absolute** error per nonblank row;
`Cold Days` counts distinct station/date pairs rather than the three lead-time
rows as three separate cold days. All metric mappings and evaluation in
ontology remain unverified until inspected in Fabric.

Generation can expose DAX measures as linked ontology metrics, but model
relationships do not automatically become bound ontology relationships. Review
and bind them after generation. Adding both models to an ontology does not
create a Power BI relationship or filter between them. The documented graph
preview does not support projecting entities bound to semantic models; a
separately validated Lakehouse-bound projection would be needed for the graph
example. See the article's preview limitations and validation spike.

## GridAssets topology and filtering

GridAssets preserves separate entity tables for the ontology demonstration,
rather than flattening them into dimensions around a fact. This makes the
asset topology explicit but is not a textbook analytical star: filters must
travel through the chain, and downstream selections do not automatically
restrict upstream assets. An analytical star could simplify some reporting,
but would be a different design and is not required for this demonstration.

| Table | Grain and role |
| --- | --- |
| Substations, Transformers, Points of Delivery, Meters | One row per identified asset or delivery point; related entity/lookup tables. Transformer capacity is at transformer grain and annual energy at delivery-point grain. |
| Meter Registers | One row per register associated with a meter; an entity/lookup table, not a reading. |
| Meter Readings | One row per reading ID: hourly interval energy or a daily cumulative register snapshot. This is the metering fact; do not sum the two reading types together. |
| Meter Reading Types, Reading Statuses, Date | One row per type, status or calendar date respectively; lookup tables that filter readings. |

The active many-to-one relationships filter in one direction, from Substations
through Transformers → Points of Delivery → Meters → Meter Registers → Meter
Readings. A transformer selection therefore restricts interval energy to its
downstream sampled registers. A register, reading, reading type, status, or Date
selection filters readings but does **not** travel back to Transformers or
Points of Delivery; their capacity and point-count measures retain any
independently applied upstream filters. Intersections of upstream and
downstream selections can leave no readings without changing the upstream
capacity. Visual-level filters or explicit DAX calculations can add different
context; these statements describe the model relationships and measures as
defined here.

The showcased metering question follows the downstream path and needs no
reverse-filtering measure. Questions that start at a downstream reading and
ask for upstream assets need an explicitly designed, validated calculation or
query; do not assume reverse propagation or enable blanket bidirectional
filtering. Cross-model ontology paths require separate binding and validation.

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

The transformer-age measure uses `TODAY()` as its as-of date at evaluation, not
the selected calendar or scenario date. It counts distinct transformer IDs with
a nonblank commissioning date **strictly before** `EDATE(TODAY(), -480)`.
For example, if today is 2026-12-23, the cutoff is 1986-12-23:

| Commissioning date | Included? |
| --- | --- |
| 1986-12-22 | Yes |
| 1986-12-23 (exactly 40 years) | No |
| 1986-12-24 | No |
| blank | No; age is unknown |

`EDATE` defines the cutoff, including its month-end behavior. This is not a
historical as-of measure; one would need a separately designed date strategy,
not a Date slicer applied to this measure. The GridAssets entity chain
represents topology rather than a pure star schema. For overload examples, the
generator assumes power factor 0.9 and divides kW by `rated kVA * 0.9`.

### Post-deployment checks

The local tests do not execute DAX or validate Direct Lake relationships.
After deploying the shared table and both updated models, run queries against
the actual Fabric models. For the default generated dataset, run this query
against GridAssets with no other filters:

```dax
EVALUATE
CALCULATETABLE(
    UNION(
        ROW("Case", "All", "Energy", [Interval Energy (kWh)],
            "Capacity", [Installed Capacity (kVA)], "Points", [Points of Delivery]),
        CALCULATETABLE(
            ROW("Case", "Transformer", "Energy", [Interval Energy (kWh)],
                "Capacity", [Installed Capacity (kVA)], "Points", [Points of Delivery]),
            Transformers[Asset ID] = "TR-001"
        ),
        CALCULATETABLE(
            ROW("Case", "Register", "Energy", [Interval Energy (kWh)],
                "Capacity", [Installed Capacity (kVA)], "Points", [Points of Delivery]),
            'Meter Registers'[Register ID] = "REG-MTR-0001"
        ),
        CALCULATETABLE(
            ROW("Case", "Mismatch", "Energy", [Interval Energy (kWh)],
                "Capacity", [Installed Capacity (kVA)], "Points", [Points of Delivery]),
            Transformers[Asset ID] = "TR-002",
            'Meter Registers'[Register ID] = "REG-MTR-0001"
        )
    ),
    'Date'[Date] = DATE(2026, 12, 22)
)
```

| Case | Energy (kWh) | Capacity (kVA) | Points |
| --- | ---: | ---: | ---: |
| All | 107.366 | 4,240 | 1,000 |
| Transformer | 8.972 | 250 | 100 |
| Register | 8.972 | 4,240 | 1,000 |
| Mismatch | BLANK | 630 | 100 |

TR-001 supplies `REG-MTR-0001`; TR-002 does not. The transformer selection
restricts readings, while the register and Date selections do not restrict
upstream measures. The 8.972 kWh includes the 0.303 kWh interval ending
2026-12-23 00:00 UTC exactly once. These expectations were checked against
the default generated source and the checked-in relationship definitions,
not executed against a deployed model in this environment. A different seed,
date, deployment, or model context may give different values; check source
data and model metadata before interpreting discrepancies. Record actual
results and validate the model and ontology bindings in the target workspace.

For the current age measure, inspect blank dates and dates within one day of
today's cutoff (this returns no rows if the deployed data has none):

```dax
EVALUATE
VAR Cutoff = EDATE(TODAY(), -480)
RETURN
    SELECTCOLUMNS(
        FILTER(
            ALL(Transformers),
            ISBLANK(Transformers[Commissioning Date])
                || (Transformers[Commissioning Date] >= Cutoff - 1
                    && Transformers[Commissioning Date] <= Cutoff + 1)
        ),
        "Asset", Transformers[Asset ID],
        "Commissioned", Transformers[Commissioning Date],
        "As Of", TODAY(),
        "Cutoff", Cutoff,
        "Age Count", CALCULATE([Transformers Older Than 40 Years])
    )
```

For unique asset IDs, a nonblank date before the cutoff should produce 1;
the cutoff date, later dates and blanks should produce BLANK (or zero when
displayed as such). Test the example dates above in a suitable isolated test
model if they are absent; do not modify production data just to test.

With no Date filter, inspect the reading categories represented in the model:

```dax
EVALUATE
SUMMARIZECOLUMNS(
    'Meter Readings'[Reading Type ID],
    'Meter Readings'[Status ID],
    "Rows", COUNTROWS('Meter Readings'),
    "Interval Energy", [Interval Energy (kWh)]
)
```

Only INTERVAL/M and INTERVAL/E groups can contribute energy. The other
groups should return BLANK; absent categories produce no row. Compare the
included groups to their source values, and use the earlier Date-filtered
query to check the midnight boundary. The query covers sampled registers only.

In WeatherConditions, with no other filters, check the signed metric and lead
intersection. For both checked-in `data/generated/gridimpact/weather_forecast.csv`
and `data/weather-workspace-source/weather_forecast.csv`, valid date
2026-12-17 has lead-2 rows issued 2026-12-15:

| Station | Forecast − observed (°C) |
| --- | ---: |
| WX-01 | +4.34 |
| WX-02 | +4.32 |
| WX-03 | +4.40 |
| Mean of three rows | +4.353333… |

For example WX-01 is −6.35 − (−10.69) = +4.34 in the generated
source, or −0.85 − (−5.19) = +4.34 in the workspace snapshot. These are
source calculations, not observed DAX results. Query the deployed model:

```dax
EVALUATE
UNION(
    CALCULATETABLE(
        ROW("Case", "All stations", "Signed error", [Signed Forecast Error (°C)]),
        'Date'[Date] = DATE(2026, 12, 17),
        'Run Date'[Date] = DATE(2026, 12, 15)
    ),
    CALCULATETABLE(
        ROW("Case", "WX-01", "Signed error", [Signed Forecast Error (°C)]),
        'Date'[Date] = DATE(2026, 12, 17),
        'Weather Stations'[Weather Station ID] = "WX-01"
    ),
    CALCULATETABLE(
        ROW("Case", "Conflicting lead", "Signed error", [Signed Forecast Error (°C)]),
        'Date'[Date] = DATE(2026, 12, 17),
        'Weather Forecast'[Lead Days] = 1
    )
)
```

Expected unformatted values are +4.353333…, +4.34 and BLANK respectively;
the model's one-decimal format rounds display values. Independently compare
source rows and run dates, including missing-value and other lead cases, because
the deployed snapshot may differ. The earlier GridAssets query checks capacity
and points for all assets and TR-001. For TR-007 the default source gives
400 kVA and 100 points. As of 2026-12-22, its strict cutoff is 1986-12-22:
three transformers qualify overall (TR-001, TR-002, TR-007), and TR-007
qualifies. The example boundary dates above test exclusion at exactly 40;
the measure changes with `TODAY()`. Record actual DAX and ontology results
alongside the evaluation date and filters. Verify `datePartOnly` relationship
behavior, calendar marking, refresh, and ontology generation with date roles.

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
