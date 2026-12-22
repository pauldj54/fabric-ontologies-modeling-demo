# Fabric IQ ontology data modeling article: draft

Dec 17, 2026 · @Paul Vicente Hernandez Moreno

## The pitch

This is a data modeling article: it builds a small grid ontology in Fabric IQ and explains the reason behind each modeling choice. Agents, rules, dashboards, version history and import are left to follow-up posts.

The article follows one model through four moves:

1. Model it: entity types, relationship types, namespaces, inheritance and shared properties.
2. Bind it: master data from a Lakehouse, load and weather series from an Eventhouse.
3. Query it: materialize a graph and run one GQL path query.
4. Export it: write the model to Turtle so it lives in a repository.

Working title: *Modeling a power grid in Fabric IQ ontology: entities, inheritance, namespaces and a graph you can query*.

The model is judged by competency questions, such as which points of delivery lose supply if a transformer fails. If it answers them without ad hoc joins, the design works.

One technical risk decides the shape of the model: whether an entity with both a Lakehouse and an Eventhouse binding can enter the graph. The feature map explains how to test that first.

## Use case: grid impact explorer

A small distribution network: secondary substations, their transformers, the points of delivery behind them, and the load and weather that stress them.

**Competency questions the model must answer**

- Which transformers ran above 80% of rated power in the last 24 hours, and how many points of delivery depend on each?
- If transformer TR-007 fails, which points of delivery and meters lose supply?
- Did the overload coincide with a cold snap at the nearest weather station?
- Which overloaded transformers are older than 40 years, and so first in line for replacement?

**Data to generate**

| Table | Store | Rows | Notes |
| --- | --- | --- | --- |
| substations | Lakehouse | 6 | Name, coordinates, owner, last\_inspection\_date, nearest\_station\_id (points into the weather model) |
| transformers | Lakehouse | 10 | Rated kVA (250, 400, 630), commissioning date 1978 to 2021, manufacturer, owner, last\_inspection\_date, SubstationId |
| points\_of\_delivery | Lakehouse | \~1,000 | TransformerId, segment (household, commercial), annual kWh |
| meters | Lakehouse | \~1,000 | PodId, type (conventional, smart), commissioning date, manufacturer, owner, last\_inspection\_date |
| weather\_stations | Lakehouse | 3 | Name, coordinates, elevation, climate zone code, owner, last\_inspection\_date |
| weather\_forecast | Lakehouse | 270 | 3 stations x 30 valid days x lead times of 1 to 3 days, forecast\_min\_c and observed\_min\_c, one model |
| transformer\_load | Eventhouse | 28,800 | 10 transformers x 96 quarter-hours x 30 days, LoadKw |
| weather\_observation | Eventhouse | 2,160 | 3 stations x 24 hours x 30 days, temp\_c, wind\_speed\_ms |

Plant one story: a four-day cold snap in the last week pushes observed daily minima below −10 °C, drives TR-007 (built 1981, 400 kVA) to roughly 110 to 120% of rating on three evenings, and raises two other transformers to 85 to 95%. The forecast issued two days ahead under-calls the cold snap by about 4 to 5 °C, so a forecast-driven check flags TR-007 as at risk but not as overloaded. Generate observed\_min\_c by aggregating the hourly series, so the Lakehouse and the Eventhouse agree. A seeded Python generator is enough: daily load profile, a temperature coefficient, and noise. The transformer-area simulation from your utility demo can seed it, as long as nothing customer-specific carries over.

**Example GQL query** (untested draft, see the note below)

```gql
MATCH (t:Transformer WHERE t.AssetId = 'TR-007')-[:supplies]->(p:PointOfDelivery)-[:hasMeter]->(m:Meter)
RETURN t.AssetId AS transformer, p.PodId AS pointOfDelivery, m.AssetId AS meter
LIMIT 200
```

This answers the impact question with a two-hop pattern and no joins. The syntax follows the [GQL quick reference](https://learn.microsoft.com/fabric/graph/gql-reference-abridged) (MATCH, inline WHERE, RETURN with AS, LIMIT). Node and edge labels get the namespace as a prefix in the graph, so copy the real label spelling from the graph model before publishing.

## Second domain: weather, and what it adds

A second semantic model needs a second domain: its own owner, its own tables, and a link back to the grid questions. I compared five candidates on the same criteria, using the ten reference diagrams as the source of table shapes.

| Candidate | Link to the grid questions | Owner and namespace | Tables to add | Simplicity | Verdict |
| --- | --- | --- | --- | --- | --- |
| Weather | Direct. Competency question 3 already needs it, and forecasts add a “could we have known” angle | Meteorology, weather | 1 new (forecast) and a richer station table | Simple. Three stations, and the shapes come straight from the observation and forecast diagrams | Pick |
| Customer and address | Medium. Answers “who is affected, by postal code”, not “why” | Customer service, customer | 3 (party, account, address) | Simple but static. Synthetic personal data still draws privacy questions in a public post | Runner-up, and a natural third namespace |
| Metering and billing | Medium. Revenue at risk | Billing, billing | 5 or more (reading, reading type, status, tariff, charge) | Heavy. It is the earlier use case 2 | Defer |
| Energy market | Weak. One bidding zone covers every substation, so prices do not explain any single transformer | Trading, market | 3 or more | Medium, and no join key to the grid | Reject for now |
| Network topology | Strong, but the same owner as the grid | Grid operations, grid | 1 (element group) | Simple | Not a second domain. Extend semantic model 1 if you want it |

**Why weather.** It is the only candidate where a question already in the use case cannot be answered from the grid tables alone. It has a different owner and refresh cadence. The Meter Management diagram already links a premise to a weather station, so the link is realistic and not invented for the demo.

**Bias check.** Weather is the incumbent, because a WeatherStation entity already exists in the model, so I scored it against the runner-up on the same columns. Customer and address loses on analytical value: it adds counts and postal codes but no new cause. It would win if the audience cared more about customer impact than grid physics.

**Where weather is weaker than it looks.** Three stations make a small model. Its best data is hourly series, and the generation flow does not create time series properties, so the second semantic model carries stations and forecasts while observations stay in the Eventhouse.

**From the diagrams to tables**

| Diagram | Demo table | Kept | Dropped |
| --- | --- | --- | --- |
| Weather Station, Climate Zone | weather\_stations | Station id, name, coordinates, elevation, climate zone code, owner, last inspection date | ICAO code and the station-to-observation cross-reference |
| Weather Forecast, Forecast Observation | weather\_forecast | Forecast id, station, valid date, lead days, run date, forecast minimum | Model and model run entities, probability, spatial grid and point. One model only |
| Weather Measure Daily | weather\_forecast.observed\_min\_c | The observed daily minimum, written onto the forecast row once the day has passed, so forecast error is a plain measure | The observation type hierarchy and the unit table. Hourly observations stay in the Eventhouse |
| Premise to Weather Station link (Meter Management) | substations.nearest\_station\_id | The link itself | Moved from premise to substation, so six substations map onto three stations and the graph stays readable |

## Two semantic models, one ontology

Split the lakehouse by owner. Both semantic models are Direct Lake over lakehouse tables, each small enough to read on one screen, and they share no table.

|  | Semantic model 1: GridAssets | Semantic model 2: WeatherConditions |
| --- | --- | --- |
| Namespace in the ontology | grid | weather |
| Tables | substations, transformers, points\_of\_delivery, meters | weather\_stations, weather\_forecast |
| Relationships in the model | substations to transformers, transformers to points\_of\_delivery, points\_of\_delivery to meters | weather\_stations to weather\_forecast |
| Measures (become ontology metrics) | Installed capacity (kVA), Points of delivery, Transformers older than 40 years | Forecast minimum (°C), Forecast error (°C), Cold days (observed minimum below −10 °C) |
| Deliberately not in the model | Load series, which stay in the Eventhouse | Hourly observations, which stay in the Eventhouse |

**Logical data model: GridAssets**

*Diagram: GridAssets: substation to meter in four tables, one key leaves the model (GridAssets logical data model, 4 tables, 3 relationships and 1 cross-model key)*

+ Semantic model 1 · namespace grid · Direct Lake over the lakehouse
+ PK
  + FK · nearest\_station\_id
  + name
  + latitude
  + longitude
  + owner
  + substations
+ PK
  + FK · substation\_id
  + manufacturer
  + rated\_kva
  + commissioning\_date
  + owner
  + last\_inspection\_date
  + transformers
+ PK · FK · transformer\_id · segment
  + points\_of\_delivery
+ PK · meter\_id
  + FK · pod\_id
  + manufacturer
  + meter\_type
  + commissioning\_date
  + owner
  + last\_inspection\_date
  + meters
+ PK · station\_id
  + weather\_stations
+ Lives in WeatherConditions
+ PK primary key, FK foreign key · exactly one · zero or many · key points into another model
+ substations — transformers, PK, points\_of\_delivery, PK: hasTransformer · 1 · 0..\* · supplies · 1 · 0..\* · pod\_id · substation\_id · transformer\_id
+ PK — meters: hasMeter · 1 · 0..\* · annual\_kwh
+ PK — weather\_stations: nearestTo · 0..\* · 1 · last\_inspection\_date

Each table becomes one entity type in the ontology: Substation, Transformer, PointOfDelivery and Meter. A substation has zero or more transformers, a transformer supplies zero or more points of delivery, and a point of delivery has zero or more meters. nearest\_station\_id is the only key that leaves the model.

**Logical data model: WeatherConditions**

*Diagram: WeatherConditions: forecasts hang off stations, and substations point in (WeatherConditions logical data model, 2 tables, 1 relationship and 1 cross-model key)*

+ Semantic model 2 · namespace weather · Direct Lake over the lakehouse
+ PK · substation\_id · FK · nearest\_station\_id
  + substations
+ Lives in GridAssets
+ PK
  + name
  + latitude
  + longitude
  + elevation\_m
  + climate\_zone\_cd
  + owner
  + last\_inspection\_date
  + weather\_stations
+ PK
  + FK · station\_id
  + run\_date
  + valid\_date
  + lead\_days
  + forecast\_min\_c
  + observed\_min\_c
  + weather\_forecast
+ PK primary key, FK foreign key · exactly one · zero or many · key points into another model
+ weather\_stations — weather\_forecast, PK: forecastFor · 1 · 0..\* · forecast\_id · station\_id
+ PK — PK: nearestTo · 0..\* · 1

weather\_stations becomes WeatherStation and weather\_forecast becomes WeatherForecast. forecastFor runs from the forecast to its station and nearestTo from the substation, so one station serves many forecasts and many substations.

**The link between them.** substations.nearest\_station\_id points into a table that lives in the other model. Neither semantic model can hold that relationship, because a model relationship needs both tables. The ontology can: nearestTo runs from Substation to WeatherStation, belongs to the grid namespace, and binds to the substations table. That one relationship type is what makes this a single ontology and not two models side by side.

**What the ontology adds that neither model has.** Equipment inheritance, the shared Owner property, namespaces, the cross-domain relationship and the two time series bindings. A semantic model gives tables, relationships and measures. The modeling constructs this article is about come on top.

**Questions only the combination answers**

- Which transformers sit behind a substation whose nearest station forecast a minimum below −8 °C within three days, and how many points of delivery depend on them?
- On the cold snap days, how far off was the two-day forecast at the station nearest to TR-007?
- Which station has the largest forecast error, and which substations and transformers lean on it?

Each one crosses nearestTo, so neither semantic model answers it alone.

## Where the ontology binds

This open question decides the shape of the article, because the documented facts pull in two directions.

**What the docs settle**

- Generation needs a published semantic model outside My workspace, with visible tables and defined relationships ([troubleshooting](https://learn.microsoft.com/en-us/fabric/iq/ontology/resources-troubleshooting)).
- Data bindings need Direct Lake mode with inbound public access on the backing lakehouse workspace. Import and DirectQuery give definitions only ([training module](https://learn.microsoft.com/en-gb/training/modules/fabric-prepare-semantic-layer/5-enterprise-ontology)).
- Generation creates entity types, properties, relationship types and metrics from measures. It does not create time series properties or relationship bindings, keys need review, and the page does not mention namespaces ([how-to](https://learn.microsoft.com/en-us/fabric/iq/ontology/how-to-generate-from-semantic-models)).
- Generate Ontology creates a new ontology item. A second semantic model can be added to an existing ontology only through the ontology agent, which reconciles overlapping tables and can create relationships across models ([concepts](https://learn.microsoft.com/en-us/fabric/iq/ontology/concepts-generate)).
- Read and Build permission is needed on every semantic model.
- Known issue: the data agent does not work with an ontology that uses semantic models for binding.

**Three paths**

| Path | How | Graph and GQL | Data agent | DAX measures as metrics | Verdict |
| --- | --- | --- | --- | --- | --- |
| A. Semantic-model bound | Generate from model 1, add model 2 with the ontology agent | Unclear. The graph takes only Delta tables from lakehouses or mirrored databases, and the docs do not say what a generated binding points at | Known issue | Yes | Primary path if the spike passes |
| B. Lakehouse bound | Hand-built entity types bound to the Delta tables, as the rest of this doc assumes. The semantic models serve BI only | Works | Not affected by the issue | No | Fallback. Loses the claim that two models link to one ontology |
| C. Generate, then rebind | Generate for the definitions, then rebind key entity types to the lakehouse tables | Possible, if rebinding is allowed | Unverified | Unverified | Try only if A fails the graph test |

**What the docs leave open (the spike)**

1. What does a generated entity binding point at, the semantic model or the backing Delta table? The Direct Lake requirement hints at the table. The Read and Build permission and the data agent issue hint at the model. The graph settles it: check whether the generated entity types appear in the graph model.
2. Can a generated entity also take an Eventhouse time series binding, and does that count as a second backing table for the graph?
3. Can nearestTo bind across the tables of the two models?
4. Assign namespaces, inheritance and the shared property after the second model is added, since the generation pages do not mention them. Check that they survive.

**Agent prompt for the second model** (untested draft, adapted from the pattern in the docs)

```text
Use the GridAssets and WeatherConditions semantic models in this workspace.
Keep Substation, Transformer, PointOfDelivery and Meter bound to GridAssets.
Keep WeatherStation and WeatherForecast bound to WeatherConditions.
Name entity types in singular PascalCase. Preserve the existing entity types
and relationships and don't create duplicate entities. Add a relationship
named nearestTo from Substation to WeatherStation. Apply the changes and
summarize the entity types, relationships and measure bindings.
```

**Recommendation.** Build both semantic models first (about an hour, since the data is synthetic and tiny), generate from the first, add the second with the prompt above, then look at one entity’s binding and at the graph before writing anything. If the graph lists the generated entity types, everything in this doc stands. If it does not, keep the two semantic models as the lead story, retitle the post (for example, Two semantic models, one ontology: modeling a power grid in Fabric IQ), and move the GQL query to a follow-up built on path B, where it works today. I would rather retitle than hide the limit. The agent is used for one step only, which does not reopen the agents topic: post 2 stays about letting the agent draft a whole model.

## Modeling decisions

Each construct is a decision with a reason, and the article earns its value by stating that reason. Eight decisions carry the model.

| Decision | Choice in GridImpact | Why | Constraint from the docs |
| --- | --- | --- | --- |
| Readings | Load and weather observations are time series properties of Transformer and WeatherStation, not entities | A reading measures something and has no identity of its own. Entities for 28,800 readings would bury the 10 transformers. | Time series binding needs a timestamp column. The graph converts time series types to their base type. |
| Delivery point and meter | PointOfDelivery and Meter are separate entities linked by hasMeter | A delivery point outlives its meters, as meter exchanges show. The German market also separates market location and metering location. | Relationship binding links one column in each source table. |
| Equipment hierarchy | Equipment is the base of Transformer and Meter and carries AssetId, Manufacturer and CommissioningDate | Both are physical assets, so “everything older than 40 years” becomes one question. | One parent per type. Derived types inherit properties but not bindings. Inherited properties cannot be removed or retyped. |
| Cross-cutting attributes | Owner and LastInspectionDate are shared properties used by Equipment, Substation and WeatherStation | Substation and WeatherStation are not equipment, so inheritance would be wrong. Is-a means inheritance; the same attribute on unrelated types means a shared property. | Shared property names are unique per ontology. Bindings stay local to each entity type. |
| Namespaces | `grid` (Equipment, Substation, Transformer, PointOfDelivery, Meter), `weather` (WeatherStation, WeatherForecast) | One namespace per semantic model and owning team: grid operations and meteorology. The weather namespace stays independent of grid, and the nearestTo relationship that links them belongs to grid. | Each concept belongs to exactly one namespace. The prefix appears on graph labels. |
| Relationship names | hasTransformer, supplies, hasMeter, nearestTo, forecastFor, each read as origin, verb, target | “Transformer supplies PointOfDelivery” is a sentence, and direction drives the GQL patterns. | Names must be unique and source data must be in OneLake. Cardinality is not documented, so state it in the description. |
| Keys | Readable string IDs such as TR-007 and SUB-03 | They are legible in query results and keep the generator deterministic. | A key must be string or integer. Entities need a key to enter the graph. |
| Graph projection | Materialize only the types and relationships with lakehouse Delta bindings. Whether semantic-model-bound types qualify is the first spike item | The graph answers topology questions. Series stay in the Eventhouse and are queried with KQL. | The graph takes only Delta tables from lakehouses or mirrored databases. Entities with several backing tables are ineligible. |

Readings, delivery point and meter, and cross-cutting attributes are judgment calls. The post should show the alternative for each and say why it lost.

## Feature map for use case 1

Every in-scope feature lands on a concrete artifact, in the order the article builds them. All of these pages are marked preview.

**Storage decision.** Master data goes to a Lakehouse, because the graph accepts only Delta tables from lakehouses or mirrored databases. Series data goes to an Eventhouse, a documented binding source that keeps later posts on the same tables. A Lakehouse also binds as time series, so the model shape would not change. Both semantic models read these same Delta tables in Direct Lake mode; the section “Where the ontology binds” covers what that does to the graph.

**Test first.** An entity with a Lakehouse binding and an Eventhouse time series binding may count as having multiple backing tables, which the graph page marks ineligible. Run that spike before writing anything.

| Move | Feature (docs) | Artifact in the demo | What the docs say that matters |
| --- | --- | --- | --- |
| 1 Model | [Entity types](https://learn.microsoft.com/en-us/fabric/iq/ontology/how-to-create-entity-types) | Equipment, Substation, Transformer, PointOfDelivery, Meter, WeatherStation, WeatherForecast | Keys must be string or integer. Property types are limited to integer, boolean, datetime, double, string. New upstream rows need a manual refresh. Naming rules are not documented. |
| 1 Model | [Relationship types](https://learn.microsoft.com/en-us/fabric/iq/ontology/how-to-create-relationship-types) | hasTransformer, supplies, hasMeter, nearestTo, forecastFor | Directed from origin to target. Names must be unique, source data must be in OneLake, cardinality is not documented. |
| 1 Model | [Namespaces](https://learn.microsoft.com/en-us/fabric/iq/ontology/how-to-use-namespaces) | `grid` (Equipment, Substation, Transformer, PointOfDelivery, Meter), `weather` (WeatherStation, WeatherForecast) | Each concept lives in exactly one namespace. The Default namespace cannot be deleted. The prefix appears in graph labels. |
| 1 Model | [Inheritance](https://learn.microsoft.com/en-us/fabric/iq/ontology/how-to-use-inheritance) | Equipment as base of Transformer and Meter (AssetId, Manufacturer, CommissioningDate) | One parent per type. Bindings are not inherited, so each derived type binds its own table. This page allows polymorphic queries over the base and its direct children, while another preview page says they are unsupported. Test it. |
| 1 Model | [Shared properties](https://learn.microsoft.com/en-us/fabric/iq/ontology/how-to-reuse-properties) | `Owner` and `LastInspectionDate`, used by Equipment, Substation and WeatherStation | Bindings stay local to each entity type; the shared property stays unbound. Overrides show a provenance badge. The Configure page labels each property Local, Inherited or Shared. |
| 1 Model | [View ontology details](https://learn.microsoft.com/en-us/fabric/iq/ontology/how-to-view-ontology-details) | Screenshots of the Full ontology, Lineage and Relationship views, plus an entity’s Configure and Instances tabs | Instances appear only after binding. The page names three canvas views and two detail tabs, no separate graph view. |
| 1 Model | [Generate from semantic models, with a second model added through the ontology agent](https://learn.microsoft.com/en-us/fabric/iq/ontology/how-to-generate-from-semantic-models) | GridAssets and WeatherConditions, both Direct Lake over the lakehouse, joined by the nearestTo relationship | Bindings need Direct Lake. Generate Ontology creates a new ontology, so the second model comes through the agent. Time series, relationship bindings and namespaces are manual. The data agent has a known issue with semantic-model bindings. |
| 2 Bind | [Bind data, static and time series](https://learn.microsoft.com/en-us/fabric/iq/ontology/how-to-bind-data) | Lakehouse Delta tables for master data; Eventhouse tables `transformer_load` and `weather_observation` with their timestamp column | Timestamp column must be datetime, date or timestamp. A second source links to the primary through a common column. Source data is not copied. |
| 3 Query | [Graph and GQL](https://learn.microsoft.com/en-us/fabric/iq/ontology/how-to-use-ontology-graph) | Graph model materialized from the Lakehouse-backed entity types and relationships; the GQL query above | Opt-in; loading takes minutes to hours. Delta tables from lakehouses or mirrored databases only. Multi-table entities ineligible. Derived types include inherited properties. The page itself shows no GQL. |
| 4 Export | [Export](https://learn.microsoft.com/en-us/fabric/iq/ontology/how-to-import-export#export-an-ontology) | `gridimpact.ttl` committed to a repository next to the data generator | Turtle or RDF/XML only. An empty ontology cannot be exported. The round trip is not lossless, and `rdfs:label` uses the entity type name. |

Source pages were read as retrieved copies dated 2026-09-19 to 2026-12-20, plus one Microsoft Learn training module for the Direct Lake requirement. Preview documentation changes quickly, so recheck each caveat before publishing.

## Article outline and scope

The post stays focused if it tells one modeling story in about 1,200 words, with eight to ten screenshots and a single GQL query.

1. **The question (\~100 words).** A network is a graph with measurements attached. “Which points of delivery lose supply if this transformer fails?” is the competency question the model must answer.
2. **Entities and keys (\~150).** Seven types, readable string keys, and why PointOfDelivery and Meter are separate.
3. **Inheritance and shared properties (\~200).** Equipment as is-a, Owner as a shared property, and what is not inherited. Screenshot: the Lineage view.
4. **Relationships and namespaces (\~200).** Names read from origin to target, ownership-based namespaces, and the prefix that shows up later in the graph. Screenshot: the Full ontology view.
5. **Binding (\~150).** Lakehouse for master data, two semantic models over it, Eventhouse for load and weather, readings as properties and not entities.
6. **Graph and GQL (\~250).** Materialize the subgraph, run the impact query, show the result and what the graph leaves out.
7. **Export (\~50).** The Turtle file in the repository, and what a round trip loses.
8. **Where it bent (\~100).** Manual refresh, ineligible entities, documentation gaps.

**Cut order if it runs long:** shared properties, view-details screenshots, export. The decisions table and the GQL query are the payoff and stay.

**Spike before writing (about half a day, including the two semantic models):**

1. Build both semantic models in Direct Lake mode, generate the ontology from the first, add the second with the ontology agent, then check one entity’s binding source and whether the graph model lists the generated entity types.
2. Bind one entity to a Lakehouse table and an Eventhouse series, then try to materialize the graph.
3. Check that Transformer and Meter nodes carry the inherited Equipment properties, and whether a query on Equipment returns derived instances.
4. Read the real node and edge label spelling in the graph model, since namespaces prefix them and the GQL query depends on it.

Publish the data generator script, the data dictionary and the Turtle file in one repository with the post, since follow-up posts build on them.

## Series roadmap

Each follow-up reuses the same ontology, data generator and Turtle file, so every post makes the next one cheaper to write.

| Post | Theme | Features (docs) | Builds on |
| --- | --- | --- | --- |
| 1 | Model it (this post) | Entity types, relationship types, namespaces, inheritance, shared properties, view details, binding, graph and GQL, export | Creates `GridImpact`, the data generator and `gridimpact.ttl` |
| 2 | Let an agent draft it | [Ontology agent](https://learn.microsoft.com/en-us/fabric/iq/ontology/how-to-use-ontology-agent), [Version history](https://learn.microsoft.com/en-us/fabric/iq/ontology/how-to-use-version-history) | Compares the agent’s draft with the hand-built model from post 1. Version history is the only undo for agent changes. |
| 3 | Ask it | [Agent integration](https://learn.microsoft.com/en-us/fabric/iq/ontology/concepts-agent-integration), [data agent setup](https://learn.microsoft.com/en-us/fabric/iq/ontology/how-to-create-data-agent), [Business rules](https://learn.microsoft.com/en-us/fabric/iq/ontology/how-to-use-rules) | Graph and bindings from post 1. Rules are descriptive only, so they serve as agent grounding, not alerting. |
| 4 | Bring a vocabulary in | [Import](https://learn.microsoft.com/en-us/fabric/iq/ontology/how-to-import-export#import-an-ontology) | The Turtle file from post 1. Import works only into an empty ontology. |
| 5 | Watch it live | [Real-Time Dashboard](https://learn.microsoft.com/en-us/fabric/real-time-intelligence/dashboard-supported-data-sources) | `transformer_load` and `weather_observation` in the Eventhouse. Not an ontology feature, so keep it short. |
| Later | Same pattern, new domain | Market communication tracker, meter-to-cash check | Namespaces and shared properties from post 1 |

End each post by naming the next one and linking the repository, so readers can start anywhere.

## Honest opinion

Narrowing to data modeling fixes the main risk I flagged: the post is now about decisions and their reasons, not a tour of fifteen features. The series idea works only if post 1 stands on its own.

**What is strong**

- A distribution network is a graph with time series attached, so every construct earns its place instead of being demonstrated for its own sake.
- Competency questions give readers a test for whether a model is good, which generic tutorials skip.
- The graph page shows no GQL at all, so a working impact query fills a real gap in the documentation.
- Your modeling background shows in the decisions table, which tutorials with freezers and stores cannot offer.

**What worries me**

- **Generic competition.** Other ontology introductions exist. If the post only lists constructs, it adds little; the reasons and the rejected alternatives are the content.
- **The graph and time series combination is the biggest unknown.** If an entity with two backing sources is ineligible for the graph, the model shape changes. The spike decides this.
- **Preview drift.** The docs appear to disagree on polymorphic queries and are silent on cardinality and naming rules. Screenshots may be stale within weeks.
- **Series risk.** Compounding needs post 1 to be useful alone. Later posts should not assume readers saw earlier ones.

**What I would do**

1. Publish post 1 as scoped, ending with the name of post 2 and the repository link.
2. Put the generator, data dictionary and Turtle file in a public repository from day one.
3. If the graph rejects a multi-source entity, say so in the post and show the workaround.
4. Keep your agentic RAG article for the architecture, and link the two so it can point back to this model.

Rough effort, my estimate: about a day and a half including the spike.
