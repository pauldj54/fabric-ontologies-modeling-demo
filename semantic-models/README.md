# GridImpact semantic models

This folder contains the Fabric item definitions for two Direct Lake semantic
models:

| Model | Lakehouse tables | Model relationships | Ontology namespace |
| --- | --- | --- | --- |
| `GridAssets` | `substations`, `transformers`, `points_of_delivery`, `meters` | Substations → Transformers → Points of Delivery → Meters | `grid` |
| `WeatherConditions` | `weather_stations`, `weather_forecast` | Weather Stations → Weather Forecast | `weather` |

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
- Keep `transformer_load` and `weather_observation` in the Eventhouse. They are
  time-series sources, not tables in either semantic model.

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
