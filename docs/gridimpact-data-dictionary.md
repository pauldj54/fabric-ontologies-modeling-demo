# GridImpact synthetic data dictionary

The generator in `scripts/generate_gridimpact_data.py` creates eight deterministic dataset CSVs and one legacy compatibility CSV for the Fabric IQ ontology showcase. It uses only Python's standard library. These are wholly synthetic records and coordinates.

Run it from the repository root:

```powershell
python scripts\generate_gridimpact_data.py
```

By default, CSVs are written to `data\generated\gridimpact`, use seed `20261222`, and end on `2026-12-22`. Change the seed or date range when needed:

```powershell
python scripts\generate_gridimpact_data.py --seed 17 --end-date 2026-12-22 --output-dir data\generated\gridimpact
```

The range includes the end date and the preceding 29 dates. Each run with the same seed and end date produces byte-identical files.

## Tables

| CSV / Fabric table | Rows | Intended store | Columns and meaning |
| --- | ---: | --- | --- |
| `substations.csv` / `substations` | 6 | Lakehouse Delta | `SubstationId` (string key), `Name`, `Latitude` and `Longitude` (synthetic decimal degrees), `Owner`, `NearestWeatherStationId` (weather-station key), `LastInspectionDate` (date). |
| `transformers.csv` / `transformers` | 10 | Lakehouse Delta | `AssetId` (string key, includes `TR-007`), `RatedKva` (integer, 250/400/630 kVA), `CommissioningDate` (date), `SubstationId` (foreign key), `Manufacturer`, `LastInspectionDate` (date). `TR-007` is rated 400 kVA and was commissioned in 1981. |
| `points_of_delivery.csv` / `points_of_delivery` | 1,000 | Lakehouse Delta | `PodId` (string key), `TransformerId` (foreign key), `Segment` (`household` or `commercial`), `AnnualKwh` (integer kWh/year). There are 100 delivery points per transformer. |
| `meters.csv` / `meters` | 1,000 | Lakehouse Delta | `AssetId` (string key), `PodId` (foreign key; one meter per delivery point), `Type` (`conventional` or `smart`), `CommissioningDate` (date), `Manufacturer`, `LastInspectionDate` (date). |
| `weather_stations.csv` / `weather_stations` | 3 | Lakehouse Delta | `WeatherStationId` (string key), `Name`, `Latitude`, `Longitude`, `ElevationM` (metres), `ClimateZoneCode`, `Owner`, `LastInspectionDate` (date). |
| `weather_forecast.csv` / `weather_forecast` | 270 | Lakehouse Delta | `ForecastId` (string key), `WeatherStationId` (foreign key), `ValidDate`, `LeadDays` (1-3), `RunDate`, `ModelName`, `ForecastMinC`, `ObservedMinC` (both °C; observed minimum is derived from hourly observations). |
| `transformer_load.csv` / `transformer_load` | 28,800 | Eventhouse | `Timestamp` (UTC, 15-minute intervals), `TransformerId` (foreign key), `LoadKw` (real kW). |
| `weather_observation.csv` / `weather_observation` | 2,160 | Eventhouse | `Timestamp` (UTC, hourly intervals), `WeatherStationId` (foreign key), `TempC` (real °C), `WindSpeedMs` (real m/s). |

The Lakehouse tables are suitable for Delta ingestion; the two time-series CSVs map directly to Eventhouse tables. CSV headers and column names are stable and intended to be used as ingestion mappings.
For compatibility, the generator also writes `weather_temperature.csv` and the
loader refreshes the `weather_temperature` Eventhouse table from
`weather_observation`, projecting only `Timestamp`, `WeatherStationId`, and
`TempC`. The compatibility CSV is not staged separately.

## Relationships and scenario

- `substations.NearestWeatherStationId` → `weather_stations.WeatherStationId`
- `transformers.SubstationId` → `substations.SubstationId`
- `points_of_delivery.TransformerId` → `transformers.AssetId`
- `meters.PodId` → `points_of_delivery.PodId`
- `transformer_load.TransformerId` → `transformers.AssetId`
- `weather_observation.WeatherStationId` → `weather_stations.WeatherStationId`
- `weather_forecast.WeatherStationId` → `weather_stations.WeatherStationId`
- Each transformer has 96 quarter-hour load readings per day for 30 days; each weather station has 24 hourly readings per day for the same range.
- Each station has one forecast per valid date and lead time (1-3 days). During the four-day cold snap in the final week, observed minima fall below -10 °C and the two-day forecast understates the cold by about 4-5 °C; `ObservedMinC` exactly matches the minimum hourly temperature for that station and day.
- A four-day cold snap occurs during the final seven days. `TR-007` reaches about 112–118% of its rated apparent-power equivalent on three evenings; `TR-003` and `TR-009` reach about 87–95%.
- Load is stored as real power in kW while equipment is rated in kVA. The generator assumes a 0.9 power factor, so `LoadKw / (RatedKva * 0.9)` is the ratio shown for the scenario. Cold temperatures also increase the baseline load, with small seeded variation.

The generated model stays intentionally small: the PDFs under `docs` are optional modeling examples, not requirements to add more entity types or complexity.

## Fabric loading

`python -m scripts.load_gridimpact_data --workspace-id <workspace-id>` discovers
the existing Lakehouse and KQL database by name and stages all eight CSVs under
`Files/gridimpact` in the Lakehouse. The six master tables are loaded as typed
Delta tables in `dbo`; the series use explicit CSV mappings and KQL
`datetime`/`string`/`real` columns. See the repository README for prerequisites
and safe retry behavior.

The default dataset covers **2026-11-23 through 2026-12-22 UTC**. The four cold
days are December 16-19, and the three stressed evenings are December 16-18,
17:00-20:45 UTC. `TR-007` supplies 100 delivery points, each with a meter.
