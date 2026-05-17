# P-CAPS Cross-City Replication Module

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)

Open-source Python module for replicating the infrastructure-crime methodology described in:

> Araujo, A.P.B.; Costa, A.P.C.S. *A Smart Urban Safety System with Region-Adaptive Crime Prediction and Patrol Optimization*. Smart Cities, 2025 (in review).

The module accepts any city's crime and infrastructure data through a documented minimum schema and produces the same statistical analyses that the paper applies to Pernambuco, Brazil. The included Chicago example reproduces the empirical cross-jurisdictional validation reported in Section 4.5.3 of the paper.

---

## What this module does

Given a city's crime events and region-level features, this module:

1. Validates the input schema and raises clear errors if any required column is missing.
2. Builds a region-period crime panel with lag and rolling features.
3. Runs the three-layer differential infrastructure-crime analysis (C3):
   - Layer 1: Random Forest feature importance
   - Layer 2: Spearman correlation with Fisher *Z* difference test
   - Layer 3: Poisson regression with crime-type interaction
4. Runs a permutation null hypothesis test on the observed Fisher *Z* values.
5. Compares the city's results side-by-side with the Pernambuco baseline (if available).

Everything is exposed through a single function: `replicate_pipeline()`.

---

## Installation

```bash
pip install -e .
```

Or, for development:

```bash
git clone https://github.com/YOUR-USERNAME/pcaps-crosscity.git
cd pcaps-crosscity
pip install -r requirements.txt
pip install -e .
```

Python 3.10 or later is required.

---

## Quick start

```python
import pandas as pd
from pcaps_crosscity import replicate_pipeline

# Load your city's data into two DataFrames following the schema in SCHEMA.md
crimes_df = pd.read_csv("my_city_crimes.csv")
features_df = pd.read_csv("my_city_features.csv")

# Run the full pipeline
results = replicate_pipeline(
    crimes_df=crimes_df,
    features_df=features_df,
    infrastructure_cols=["paving_pct", "lighting_pct", "sidewalk_pct"],
    city_name="my_city",
    output_dir="./output",
)

# Inspect results
print(results["spearman_fisher_z"])
print(results["poisson_interaction"])
```

Output files are written to `./output/`:

- `my_city_spearman_fisher_z.csv` — Spearman correlations and Fisher Z tests
- `my_city_poisson_interaction.csv` — Poisson interaction coefficients
- `my_city_permutation_test.csv` — Permutation test results (if requested)

---

## Input data schema

The module enforces a **minimum schema** so that any city can be analyzed without re-writing code. The schema is documented in [SCHEMA.md](SCHEMA.md).

In summary:

**Crime events** — one row per incident:

| Column | Type | Description |
|---|---|---|
| `date` | datetime-parseable string | Date of the event |
| `latitude` | float | Decimal degrees |
| `longitude` | float | Decimal degrees |
| `region_id` | string | Operational region (e.g., Chicago community area, Pernambuco ISA) |
| `category` | string | Either `"violent_life"` or `"property"` |

**Region features** — one row per region:

| Column | Type | Description |
|---|---|---|
| `region_id` | string | Matches the crime events |
| `income_median` | float | Median monthly income (local currency) |
| `n_residents` | int | Population |
| `infrastructure_*` | float | Any number of infrastructure indicators (see SCHEMA.md) |

If a required column is missing or has the wrong type, `validate_schema()` raises a `ValueError` with a description of the issue.

---

## Examples

The [`examples/`](examples/) directory contains complete worked examples:

- **`chicago_pipeline.py`** — Downloads Chicago Open Data (crime incidents, ACS demographics, street-light infrastructure), builds the minimum-schema DataFrames, and runs the replication pipeline. Reproduces the result reported in Section 4.5.3 of the paper (Spearman ρ = +0.890 between street-light count and crime count).
- **`chicago_replication.ipynb`** — Jupyter notebook walkthrough of the same flow with intermediate inspections.

To run the Chicago example:

```bash
# 1. Copy the .env template and fill in your API keys
cp .env.example .env
# Edit .env and set CENSUS_API_KEY and CHICAGO_APP_TOKEN
# (free; see docs/api_keys.md for how to obtain them)

# 2. Run the pipeline
python examples/chicago_pipeline.py
```

---

## API reference

### `replicate_pipeline(crimes_df, features_df, infrastructure_cols, city_name, output_dir)`

End-to-end driver. Returns a dict with keys `"spearman_fisher_z"` and `"poisson_interaction"`, each containing a `pd.DataFrame` with one row per infrastructure variable.

### `validate_schema(crimes_df, features_df, schema=REQUIRED_SCHEMA)`

Validates the input. Raises `ValueError` if any required column is missing.

### `run_c3_analysis(cvli_df, cvp_df, features_df, infrastructure_cols)`

Lower-level function that runs the three C3 layers and returns the results dict.

### `permutation_test_c3(cvli_w, cvp_w, infrastructure_cols, n_permutations=2000)`

Runs the permutation null test. Returns a DataFrame with the observed Fisher *Z* and the permutation *p*-value for each variable.

### `compare_to_pe(city_results, pe_results)`

Side-by-side comparison of city-X results against Pernambuco baseline.

Full docstrings are available in [`pcaps_crosscity/crosscity.py`](pcaps_crosscity/crosscity.py).

---

## Citing this module

If you use this module in academic work, please cite:

```bibtex
@article{araujo2025pcaps,
  title={A Smart Urban Safety System with Region-Adaptive Crime Prediction
         and Patrol Optimization},
  author={Araujo, Ana Paula de Barros and Costa, Ana Paula Cabral Seixas},
  journal={Smart Cities},
  year={2025},
  note={in review}
}

@software{araujo2025pcaps_software,
  title={pcaps-crosscity: Cross-city replication module for P-CAPS},
  author={Araujo, Ana Paula de Barros and Costa, Ana Paula Cabral Seixas},
  year={2025},
  url={https://github.com/YOUR-USERNAME/pcaps-crosscity}
}
```

---

## License

This software is released under the MIT License. See [LICENSE](LICENSE) for the full text.

The methodology and findings are described in the paper cited above. The Chicago Open Data used in the example is released by the City of Chicago under its own terms ([Chicago Data Portal terms of use](https://data.cityofchicago.org/)).

---

## Contact

- Ana Paula de Barros Araujo — anapaula.araujo@ufpe.br (corresponding author)
- Ana Paula Cabral Seixas Costa — apcabral@cdsid.org.br

Center for Decision Systems and Information Development (CDSID), Universidade Federal de Pernambuco (UFPE), Recife, PE, Brazil.

For bug reports and feature requests, please [open an issue](https://github.com/YOUR-USERNAME/pcaps-crosscity/issues).
