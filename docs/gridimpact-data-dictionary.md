# GridImpact synthetic data dictionary

The generator in `scripts/generate_gridimpact_data.py` creates sixteen deterministic dataset CSVs and one legacy compatibility CSV for the Fabric IQ ontology showcase. It uses only Python's standard library. These are wholly synthetic records and coordinates.

Run it from the repository root:

```powershell
python scripts\generate_gridimpact_data.py
```

By default, CSVs are written to `data\generated\gridimpact`, use seed `20261222`, and end on `2026-12-22`. Change the seed or date range when needed:

```powershell
python scripts\generate_gridimpact_data.py --seed 17 --end-date 2026-12-22 --output-dir data\generated\gridimpact
```

The range includes the end date and the preceding 29 dates. Each run with the same seed and end date produces byte-identical files.
The checked-in weather extension instead uses the deployed workspace input
snapshot in `data\weather-workspace-source`: its original cold-snap temperatures
differ from the later generator scenario. To reproduce only the three extension
files against that snapshot, without rewriting the other datasets, run
`python scripts\generate_gridimpact_data.py --weather-only --weather-source-dir data\weather-workspace-source`.
Without `--weather-source-dir`, the extension follows the currently generated
weather data instead. Use source files matching the target workspace before loading.

## Tables

| CSV / Fabric table | Rows | Intended store | Columns and meaning |
| --- | ---: | --- | --- |
| `calendar_dates.csv` / `conformed.calendar_dates` | 21,184 | Lakehouse Delta | One row per UTC calendar date; `Date`, `Year`, `Quarter`, `MonthNumber`, `Month`, `Day`, `WeekdayNumber` (Monday=1), and `Weekday`. |
| `substations.csv` / `grid.substations` | 6 | Lakehouse Delta | `SubstationId` (string key), `Name`, `Latitude` and `Longitude` (synthetic decimal degrees), `Owner`, `NearestWeatherStationId` (weather-station key), `LastInspectionDate` (date). |
| `transformers.csv` / `grid.transformers` | 10 | Lakehouse Delta | `AssetId` (string key, includes `TR-007`), `RatedKva` (integer, 250/400/630 kVA), `CommissioningDate` (date), `SubstationId` (foreign key), `Manufacturer`, `LastInspectionDate` (date). `TR-007` is rated 400 kVA and was commissioned in 1981. |
| `points_of_delivery.csv` / `grid.points_of_delivery` | 1,000 | Lakehouse Delta | `PodId` (string key), `TransformerId` (foreign key), `Segment` (`household` or `commercial`), `AnnualKwh` (integer kWh/year). There are 100 delivery points per transformer. |
| `meters.csv` / `grid.meters` | 1,000 | Lakehouse Delta | `AssetId` (string key), `PodId` (foreign key; one meter per delivery point), `Type` (`conventional` or `smart`), `CommissioningDate` (date), `Manufacturer`, `LastInspectionDate` (date). |
| `meter_registers.csv` / `grid.meter_registers` | 10 | Lakehouse Delta | `RegisterId` (key), `MeterId` (foreign key), `Quantity` (imported energy), `Multiplier` (1). One smart meter is sampled per transformer. |
| `meter_reading_types.csv` / `grid.meter_reading_types` | 2 | Lakehouse Delta | `ReadingTypeId` (`INTERVAL` or `ACCUMULATION`), `Description`, `Unit` (`kWh`). |
| `reading_statuses.csv` / `grid.reading_statuses` | 4 | Lakehouse Delta | `StatusId` (`M` measured, `E` estimated, `I` invalid, `N` missing), `Description`. |
| `meter_readings.csv` / `grid.meter_readings` | 1,760 | Lakehouse Delta | `ReadingId` (key), `RegisterId`, `ReadingTypeId`, `StatusId`, `ReadingTimestamp`, `ValueKwh`, `IntervalStart`, `IntervalEnd`. |
| `weather_stations.csv` / `weather.weather_stations` | 3 | Lakehouse Delta | `WeatherStationId` (string key), `Name`, `Latitude`, `Longitude`, `ElevationM` (metres), `ClimateZoneCode`, `Owner`, `LastInspectionDate` (date). |
| `weather_forecast.csv` / `weather.weather_forecast` | 270 | Lakehouse Delta | `ForecastId` (string key), `WeatherStationId` (foreign key), `ValidDate`, `LeadDays` (1-3), `RunDate`, `ModelName`, `ForecastMinC`, `ObservedMinC` (both °C; observed minimum is derived from hourly observations). |
| `transformer_load.csv` / `transformer_load` | 28,800 | Eventhouse | `Timestamp` (UTC, 15-minute intervals), `TransformerId` (foreign key), `LoadKw` (real kW). |
| `weather_observation.csv` / `weather_observation` | 2,160 | Eventhouse | `Timestamp` (UTC, hourly intervals), `WeatherStationId` (foreign key), `TempC` (real °C), `WindSpeedMs` (real m/s). |
| `observation_types.csv` / `weather.observation_types` | 2 | Lakehouse Delta | `ObservationTypeId`, `Name`, and `Unit` for temperature and wind speed. |
| `weather_observations.csv` / `weather.weather_observations` | 1,440 | Lakehouse Delta | `ObservationId`, `WeatherStationId`, `ObservationTypeId`, `ObservationTimestamp` (UTC), and `Value`. One row per station, hour, and observation type. |
| `weather_forecast_measures.csv` / `weather.weather_forecast_measures` | 252 | Lakehouse Delta | `ForecastMeasureId`, `WeatherStationId`, `ObservationTypeId`, `ValidDate`, `RunDate`, `LeadDays`, `Statistic`, and `ForecastValue`. One row per station, valid day, lead time, and type. |

The default calendar runs from 1970-01-01 to 2027-12-31, covering the scenario's
asset dates, observations, forecast run dates, and future valid dates. Its end
extends through the full year after the forecast horizon; earlier scenario dates
extend its start if needed. Generate it independently with `--calendar-only`.

The Lakehouse tables are suitable for Delta ingestion; the two time-series CSVs map directly to Eventhouse tables.
For compatibility, the generator also writes `weather_temperature.csv` and the
loader refreshes the `weather_temperature` Eventhouse table from
`weather_observation`, projecting only `Timestamp`, `WeatherStationId`, and
`TempC`. The compatibility CSV is not staged separately.

## Relationships and scenario

- `substations.NearestWeatherStationId` → `weather_stations.WeatherStationId`
- `transformers.SubstationId` → `substations.SubstationId`
- `points_of_delivery.TransformerId` → `transformers.AssetId`
- `meters.PodId` → `points_of_delivery.PodId`
- `meter_registers.MeterId` → `meters.AssetId`
- `meter_readings.RegisterId` → `meter_registers.RegisterId`
- `meter_readings.ReadingTypeId` → `meter_reading_types.ReadingTypeId`
- `meter_readings.StatusId` → `reading_statuses.StatusId`
- `transformer_load.TransformerId` → `transformers.AssetId`
- `weather_observation.WeatherStationId` → `weather_stations.WeatherStationId`
- `weather_forecast.WeatherStationId` → `weather_stations.WeatherStationId`
- Both new weather facts reference `weather.weather_stations` and `weather.observation_types`.
- Each transformer has 96 quarter-hour load readings per day for 30 days; each weather station has 24 hourly readings per day for the same range.
- Each station has one forecast per valid date and lead time (1-3 days). During the four-day cold snap in the final week, observed minima fall below -10 °C and the two-day forecast understates the cold by about 4-5 °C; `ObservedMinC` exactly matches the minimum hourly temperature for that station and day.
- A four-day cold snap occurs during the final seven days. `TR-007` reaches about 112–118% of its rated apparent-power equivalent on three evenings; `TR-003` and `TR-009` reach about 87–95%.
- Load is stored as real power in kW while equipment is rated in kVA. The generator assumes a 0.9 power factor, so `LoadKw / (RatedKva * 0.9)` is the ratio shown for the scenario. Cold temperatures also increase the baseline load, with small seeded variation.

Meter readings cover the final seven days: each sampled register has 168 hourly
interval readings and eight daily boundary snapshots. Interval timestamps mark
the end of the interval; snapshots have no interval bounds. The measured and
estimated interval values are additive kWh. Invalid and missing intervals have
null values; cumulative snapshots still reflect the simulated underlying usage,
so those days cannot be fully reconciled from visible interval values.
Snapshots are cumulative and must not be summed as consumption. The sampled
meters represent only a subset of each transformer's customers.

The new observations start three days before the meter-reading week and end on
its final day. Their temperature and wind values exactly match the existing
hourly Eventhouse input represented by the workspace snapshot. New forecast valid dates run from the first meter day
through seven days after the last; each date has one-, two-, and three-day lead
times. Temperature forecasts are daily minima and match the existing forecast
table represented by that snapshot where dates overlap; wind forecasts are daily means. Forecasts after the
last observation date are synthetic predictions, not observed values. Do not
aggregate values across types with different units or sum the different
forecasts for the same valid day.

## Fabric loading

`python -m scripts.load_gridimpact_data --workspace-id <workspace-id>` discovers
the existing Lakehouse and KQL database by name and stages thirteen CSVs under
`Files/gridimpact` in the Lakehouse. Eleven Lakehouse tables are loaded as typed
Delta tables in `grid` (eight grid/metering tables), `weather`
(`weather_stations`, `weather_forecast`), and `conformed` (`calendar_dates`); the series use explicit CSV mappings and KQL
`datetime`/`string`/`real` columns. See the repository README for prerequisites
and safe retry behavior.

Run `python -m scripts.load_gridimpact_data --workspace-id <workspace-id> --weather-only`
to stage the three new CSVs and create their tables in the `weather` schema.
This requires a schema-enabled Lakehouse and never overwrites a different
existing table. It leaves the other Lakehouse and Eventhouse tables unchanged.
No loader mode writes to `dbo`. For existing deployments, use the
[two-phase migration](../README.md#migrate-an-existing-dbo-deployment) rather than
regenerating data, and rewire consumers before removing the old sources.

The default dataset covers **2026-11-23 through 2026-12-22 UTC**. The four cold
days are December 16-19, and the three stressed evenings are December 16-18,
17:00-20:45 UTC. `TR-007` supplies 100 delivery points, each with a meter.
