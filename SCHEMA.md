# Input Data Schema

This document defines the **minimum data schema** required to run the P-CAPS cross-city replication pipeline.

The pipeline is data-format agnostic above the schema layer: as long as your two DataFrames conform to the columns and types below, the pipeline runs without modification. The `validate_schema()` function checks these requirements before any processing starts and raises a clear `ValueError` if anything is missing or malformed.

---

## 1. Crime events DataFrame

A long-format table where each row is one criminal incident.

### Required columns

| Column | Type | Format | Description | Example |
|---|---|---|---|---|
| `date` | string or datetime | ISO 8601 parseable (`YYYY-MM-DD` or `YYYY-MM-DDTHH:MM:SS`) | Date of the event | `2024-03-15` |
| `latitude` | float | Decimal degrees, WGS84 | Latitude | `-8.0476` |
| `longitude` | float | Decimal degrees, WGS84 | Longitude | `-34.8770` |
| `region_id` | string | Any non-empty unique identifier | Operational region the event belongs to | `"ISA_05"`, `"community_8"` |
| `category` | string | Must be `"violent_life"` or `"property"` | Crime category | `"violent_life"` |

### Notes on `category`

Map your local crime taxonomy to the two-category scheme used by the pipeline:

- **`violent_life`** — crimes targeting a person with intent to harm or kill. Examples: homicide, attempted homicide, assault with weapon, battery, sexual assault.
- **`property`** — crimes targeting property, with or without violence to the owner. Examples: robbery, theft, burglary, vehicle theft.

The module exposes `CHICAGO_CATEGORY_MAP` as an example mapping from Chicago IUCR codes. Adapt it for your jurisdiction:

```python
from pcaps_crosscity import CHICAGO_CATEGORY_MAP
print(CHICAGO_CATEGORY_MAP)
# {'HOMICIDE': 'violent_life', 'BATTERY': 'violent_life',
#  'ROBBERY': 'property', 'THEFT': 'property', ...}
```

### Quality notes

- Records with missing coordinates are dropped by the spatial-join step. Report the dropped fraction; in Pernambuco, 42.79% of property-crime records lacked coordinates.
- Records outside the surveyed region (failing the `within` predicate against your region geometry) are excluded.

---

## 2. Region features DataFrame

A wide-format table where each row is one operational region.

### Required columns

| Column | Type | Unit | Description |
|---|---|---|---|
| `region_id` | string | — | Matches `region_id` in the crimes DataFrame |
| `income_median` | float | Local currency, monthly | Median household income |
| `n_residents` | int | individuals | Population denominator |

### Infrastructure columns

In addition, you provide one or more **infrastructure indicator columns** named at your discretion (e.g., `paving_pct`, `streetlight_count`, `sidewalk_coverage`). The names are passed to `replicate_pipeline()` via the `infrastructure_cols` argument:

```python
results = replicate_pipeline(
    crimes_df=...,
    features_df=...,
    infrastructure_cols=["paving_pct", "lighting_pct", "sidewalk_pct"],
    ...
)
```

Pernambuco uses **percent-of-residents** indicators from IBGE Census 2022 (e.g., share of residents in the region whose dwelling lies on a block face with paved roads). Chicago uses **per-region counts** (e.g., total street-light units in the community area).

Both work; the C3 layers are correlation- and rank-based and are insensitive to the absolute scale of the indicator. The interpretation of the sign, however, depends on what the indicator measures. Document this carefully when reporting results.

---

## 3. Schema validation example

```python
from pcaps_crosscity import validate_schema, REQUIRED_SCHEMA

try:
    validate_schema(crimes_df, features_df, REQUIRED_SCHEMA)
    print("Schema OK.")
except ValueError as exc:
    print(f"Schema problem: {exc}")
    # Typical output:
    # "Crime DataFrame missing columns: {'category'}"
    # or
    # "category must be in {'violent_life', 'property'}, got {'HOMICIDE'}"
```

---

## 4. Schema for the optional region geometry

If you want the spatial-join step (Section 3.2 of the paper), provide a third object:

- A `geopandas.GeoDataFrame` with the same `region_id` column and a `geometry` column holding region polygons in **WGS84 (EPSG:4326)** or **SIRGAS 2000 (EPSG:4674)**.

This is **optional**. If you already have crime events pre-tagged with `region_id` (as the Chicago example does, using the `community_area` field from Chicago Open Data), you do not need geometry: the pipeline aggregates by `region_id` directly.

---

## 5. Output schema

After `replicate_pipeline()` finishes, you get a dict with two DataFrames:

### `spearman_fisher_z`

| Column | Description |
|---|---|
| `variable` | Name of the infrastructure column |
| `rho_cvli` | Spearman correlation with violent-life crime count |
| `rho_cvp` | Spearman correlation with property crime count |
| `p_cvli`, `p_cvp` | Per-correlation p-values |
| `n_cvli`, `n_cvp` | Sample sizes |
| `fisher_z` | Test statistic for difference of correlations |
| `p_fisher` | p-value of the Fisher Z test |
| `sig_001` | True if `p_fisher < 0.001` |

### `poisson_interaction`

| Column | Description |
|---|---|
| `variable` | Name of the infrastructure column |
| `coef_infra` | Main effect of the infrastructure variable |
| `coef_is_cvp` | Main effect of crime-category dummy |
| `coef_interaction` | Crime-type × infrastructure interaction |
| `p_interaction` | p-value of the interaction term |
| `n` | Sample size |

For the permutation test (separate call):

### `permutation_test`

| Column | Description |
|---|---|
| `variable` | Name of the infrastructure column |
| `observed_fisher_z` | Fisher Z observed on the real data |
| `permutation_p_value` | Proportion of permuted Z values that exceeded the observed |
| `n_permutations` | Number of permutations |
| `reject_null_at_001` | True if `p < 0.001` |

---

## 6. Adapting to your jurisdiction

A few practical suggestions for adapting the schema:

- **Region granularity**: pick the smallest operational unit that has stable boundaries over your study period. Pernambuco uses Integrated Security Areas (ISAs, 26 units); Chicago uses community areas (77 units). Census tracts work too if you have enough crime volume per tract.
- **Aggregation period**: the `build_panel()` helper supports `'Q'` (quarter, default), `'M'` (month), or any pandas offset alias. Choose based on signal density: monthly works for high-volume crime, quarterly is the default for general use.
- **Infrastructure indicators**: prefer indicators that map physical reality (presence of sidewalks, lighting, drainage) rather than survey-derived perceptions. Indicators known to correlate with public investment (bike lanes, wheelchair ramps) act as proxies for urban modernization in the paper.
- **Income variable**: monthly median income is recommended over mean because of right-skew in most cities. Use the same currency throughout.
- **Multiple languages / encodings**: the module handles UTF-8 throughout, including accented region names.

---

## 7. Common pitfalls

| Symptom | Likely cause | Fix |
|---|---|---|
| `ValueError: date column not parseable` | Mixed format date strings | Pre-process with `pd.to_datetime(df['date'], errors='coerce')` |
| Empty `spearman_fisher_z` rows | All values were dropped due to NaN | Check that `infrastructure_cols` columns have non-null values |
| Fisher *Z* extremely large (|Z| > 100) | Very high *n* with strong correlation | Normal when *n* > 10,000 tracts; not a bug |
| Identical results across many cities | Likely loaded wrong DataFrame | Print `crimes_df['region_id'].nunique()` to confirm |

If you encounter any other issue, please [open an issue on GitHub](https://github.com/YOUR-USERNAME/pcaps-crosscity/issues).
