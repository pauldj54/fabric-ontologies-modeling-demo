# Fabric IQ ontology data modeling article: draft

Dec 17, 2026 · @Paul Vicente Hernandez Moreno

## The pitch

This is a data modeling article: it builds a small grid ontology in Fabric IQ and explains the reason behind each modeling choice. Agents, rules, dashboards, version history and import are left to follow-up posts.

The article follows one model through four moves:

1. Model it: entity types, relationship types, namespaces, inheritance and shared properties.
2. Bind it: master data from a Lakehouse, load and temperature series from an Eventhouse.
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
| substations | Lakehouse | 6 | Name, coordinates, Owner, nearest weather station |
| transformers | Lakehouse | 10 | Rated kVA (250, 400, 630), commissioning date 1978 to 2021, SubstationId |
| points\_of\_delivery | Lakehouse | \~1,000 | TransformerId, segment (household, commercial), annual kWh |
| meters | Lakehouse | \~1,000 | PodId, type (conventional, smart), commissioning date |
| weather\_stations | Lakehouse | 3 | Name, coordinates |
| transformer\_load | Eventhouse | 28,800 | 10 transformers x 96 quarter-hours x 30 days, LoadKw |
| weather\_temperature | Eventhouse | 2,160 | 3 stations x 24 hours x 30 days, TempC |

Plant one story: a four-day cold snap in the last week pushes TR-007 (built 1981, 400 kVA) to roughly 110 to 120% of rating on three evenings, and two other transformers to 85 to 95%. A seeded Python generator is enough: daily load profile, a temperature coefficient, and noise. The transformer-area simulation from your utility demo can seed it, as long as nothing customer-specific carries over.

**Example GQL query** (untested draft, see the note below)

```gql
MATCH (t:Transformer WHERE t.AssetId = 'TR-007')-[:supplies]->(p:PointOfDelivery)-[:hasMeter]->(m:Meter)
RETURN t.AssetId AS transformer, p.PodId AS pointOfDelivery, m.AssetId AS meter
LIMIT 200
```

This answers the impact question with a two-hop pattern and no joins. The syntax follows the [GQL quick reference](https://learn.microsoft.com/fabric/graph/gql-reference-abridged) (MATCH, inline WHERE, RETURN with AS, LIMIT). Node and edge labels get the namespace as a prefix in the graph, so copy the real label spelling from the graph model before publishing.

## Modeling decisions

Each construct is a decision with a reason, and the article earns its value by stating that reason. Eight decisions carry the model.

| Decision | Choice in GridImpact | Why | Constraint from the docs |
| --- | --- | --- | --- |
| Readings | Load and temperature are time series properties of Transformer and WeatherStation, not entities | A reading measures something and has no identity of its own. Entities for 28,800 readings would bury the 10 transformers. | Time series binding needs a timestamp column. The graph converts time series types to their base type. |
| Delivery point and meter | PointOfDelivery and Meter are separate entities linked by hasMeter | A delivery point outlives its meters, as meter exchanges show. The German market also separates market location and metering location. | Relationship binding links one column in each source table. |
| Equipment hierarchy | Equipment is the base of Transformer and Meter and carries AssetId, Manufacturer and CommissioningDate | Both are physical assets, so “everything older than 40 years” becomes one question. | One parent per type. Derived types inherit properties but not bindings. Inherited properties cannot be removed or retyped. |
| Cross-cutting attributes | Owner and LastInspectionDate are shared properties used by Equipment, Substation and WeatherStation | Substation and WeatherStation are not equipment, so inheritance would be wrong. Is-a means inheritance; the same attribute on unrelated types means a shared property. | Shared property names are unique per ontology. Bindings stay local to each entity type. |
| Namespaces | `grid` (Equipment, Substation, Transformer, Meter), `supply` (PointOfDelivery), `environment` (WeatherStation) | They follow ownership: asset management, supply, meteorology. Six types do not need three namespaces; the split shows the pattern a larger model would need. | Each concept belongs to exactly one namespace. The prefix appears on graph labels. |
| Relationship names | hasTransformer, supplies, hasMeter, nearestTo, each read as origin, verb, target | “Transformer supplies PointOfDelivery” is a sentence, and direction drives the GQL patterns. | Names must be unique and source data must be in OneLake. Cardinality is not documented, so state it in the description. |
| Keys | Readable string IDs such as TR-007 and SUB-03 | They are legible in query results and keep the generator deterministic. | A key must be string or integer. Entities need a key to enter the graph. |
| Graph projection | Materialize only the Lakehouse-backed types and relationships | The graph answers topology questions. Series stay in the Eventhouse and are queried with KQL. | The graph takes only Delta tables from lakehouses or mirrored databases. Entities with several backing tables are ineligible. |

Readings, delivery point and meter, and cross-cutting attributes are judgment calls. The post should show the alternative for each and say why it lost.

## Feature map for use case 1

Every in-scope feature lands on a concrete artifact, in the order the article builds them. All of these pages are marked preview.

**Storage decision.** Master data goes to a Lakehouse, because the graph accepts only Delta tables from lakehouses or mirrored databases. Series data goes to an Eventhouse, a documented binding source that keeps later posts on the same tables. A Lakehouse also binds as time series, so the model shape would not change.

**Test first.** An entity with a Lakehouse binding and an Eventhouse time series binding may count as having multiple backing tables, which the graph page marks ineligible. Run that spike before writing anything.

| Move | Feature (docs) | Artifact in the demo | What the docs say that matters |
| --- | --- | --- | --- |
| 1 Model | [Entity types](https://learn.microsoft.com/en-us/fabric/iq/ontology/how-to-create-entity-types) | Equipment, Substation, Transformer, PointOfDelivery, Meter, WeatherStation | Keys must be string or integer. Property types are limited to integer, boolean, datetime, double, string. New upstream rows need a manual refresh. Naming rules are not documented. |
| 1 Model | [Relationship types](https://learn.microsoft.com/en-us/fabric/iq/ontology/how-to-create-relationship-types) | hasTransformer, supplies, hasMeter, nearestTo | Directed from origin to target. Names must be unique, source data must be in OneLake, cardinality is not documented. |
| 1 Model | [Namespaces](https://learn.microsoft.com/en-us/fabric/iq/ontology/how-to-use-namespaces) | `grid` (Equipment, Substation, Transformer, Meter), `supply` (PointOfDelivery), `environment` (WeatherStation) | Each concept lives in exactly one namespace. The Default namespace cannot be deleted. The prefix appears in graph labels. |
| 1 Model | [Inheritance](https://learn.microsoft.com/en-us/fabric/iq/ontology/how-to-use-inheritance) | Equipment as base of Transformer and Meter (AssetId, Manufacturer, CommissioningDate) | One parent per type. Bindings are not inherited, so each derived type binds its own table. This page allows polymorphic queries over the base and its direct children, while another preview page says they are unsupported. Test it. |
| 1 Model | [Shared properties](https://learn.microsoft.com/en-us/fabric/iq/ontology/how-to-reuse-properties) | `Owner` and `LastInspectionDate`, used by Equipment, Substation and WeatherStation | Bindings stay local to each entity type; the shared property stays unbound. Overrides show a provenance badge. The Configure page labels each property Local, Inherited or Shared. |
| 1 Model | [View ontology details](https://learn.microsoft.com/en-us/fabric/iq/ontology/how-to-view-ontology-details) | Screenshots of the Full ontology, Lineage and Relationship views, plus an entity’s Configure and Instances tabs | Instances appear only after binding. The page names three canvas views and two detail tabs, no separate graph view. |
| 2 Bind | [Bind data, static and time series](https://learn.microsoft.com/en-us/fabric/iq/ontology/how-to-bind-data) | Lakehouse Delta tables for master data; Eventhouse tables `transformer_load` and `weather_temperature` with their timestamp column | Timestamp column must be datetime, date or timestamp. A second source links to the primary through a common column. Source data is not copied. |
| 3 Query | [Graph and GQL](https://learn.microsoft.com/en-us/fabric/iq/ontology/how-to-use-ontology-graph) | Graph model materialized from the Lakehouse-backed entity types and relationships; the GQL query above | Opt-in; loading takes minutes to hours. Delta tables from lakehouses or mirrored databases only. Multi-table entities ineligible. Derived types include inherited properties. The page itself shows no GQL. |
| 4 Export | [Export](https://learn.microsoft.com/en-us/fabric/iq/ontology/how-to-import-export#export-an-ontology) | `gridimpact.ttl` committed to a repository next to the data generator | Turtle or RDF/XML only. An empty ontology cannot be exported. The round trip is not lossless, and `rdfs:label` uses the entity type name. |

Source pages were read as retrieved copies dated 2026-09-19 to 2026-12-06. Preview documentation changes quickly, so recheck each caveat before publishing.

## Article outline and scope

The post stays focused if it tells one modeling story in about 1,200 words, with eight to ten screenshots and a single GQL query.

1. **The question (\~100 words).** A network is a graph with measurements attached. “Which points of delivery lose supply if this transformer fails?” is the competency question the model must answer.
2. **Entities and keys (\~150).** Six types, readable string keys, and why PointOfDelivery and Meter are separate.
3. **Inheritance and shared properties (\~200).** Equipment as is-a, Owner as a shared property, and what is not inherited. Screenshot: the Lineage view.
4. **Relationships and namespaces (\~200).** Names read from origin to target, ownership-based namespaces, and the prefix that shows up later in the graph. Screenshot: the Full ontology view.
5. **Binding (\~150).** Lakehouse for master data, Eventhouse for load and temperature, readings as properties and not entities.
6. **Graph and GQL (\~250).** Materialize the subgraph, run the impact query, show the result and what the graph leaves out.
7. **Export (\~50).** The Turtle file in the repository, and what a round trip loses.
8. **Where it bent (\~100).** Manual refresh, ineligible entities, documentation gaps.

**Cut order if it runs long:** shared properties, view-details screenshots, export. The decisions table and the GQL query are the payoff and stay.

**Spike before writing (about two hours):**

1. Bind one entity to a Lakehouse table and an Eventhouse series, then try to materialize the graph.
2. Check that Transformer and Meter nodes carry the inherited Equipment properties, and whether a query on Equipment returns derived instances.
3. Read the real node and edge label spelling in the graph model, since namespaces prefix them and the GQL query depends on it.

Publish the data generator script, the data dictionary and the Turtle file in one repository with the post, since follow-up posts build on them.

## Series roadmap

Each follow-up reuses the same ontology, data generator and Turtle file, so every post makes the next one cheaper to write.

| Post | Theme | Features (docs) | Builds on |
| --- | --- | --- | --- |
| 1 | Model it (this post) | Entity types, relationship types, namespaces, inheritance, shared properties, view details, binding, graph and GQL, export | Creates `GridImpact`, the data generator and `gridimpact.ttl` |
| 2 | Let an agent draft it | [Ontology agent](https://learn.microsoft.com/en-us/fabric/iq/ontology/how-to-use-ontology-agent), [Version history](https://learn.microsoft.com/en-us/fabric/iq/ontology/how-to-use-version-history) | Compares the agent’s draft with the hand-built model from post 1. Version history is the only undo for agent changes. |
| 3 | Ask it | [Agent integration](https://learn.microsoft.com/en-us/fabric/iq/ontology/concepts-agent-integration), [data agent setup](https://learn.microsoft.com/en-us/fabric/iq/ontology/how-to-create-data-agent), [Business rules](https://learn.microsoft.com/en-us/fabric/iq/ontology/how-to-use-rules) | Graph and bindings from post 1. Rules are descriptive only, so they serve as agent grounding, not alerting. |
| 4 | Bring a vocabulary in | [Import](https://learn.microsoft.com/en-us/fabric/iq/ontology/how-to-import-export#import-an-ontology) | The Turtle file from post 1. Import works only into an empty ontology. |
| 5 | Watch it live | [Real-Time Dashboard](https://learn.microsoft.com/en-us/fabric/real-time-intelligence/dashboard-supported-data-sources) | `transformer_load` and `weather_temperature` in the Eventhouse. Not an ontology feature, so keep it short. |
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
