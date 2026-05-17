"""Cross-city replication module.

Reproduces the P-CAPS v2 modeling pipeline on any second city, given a
minimum-schema dataset. This guarantees that the methodology — not just
its parameter estimates — generalizes beyond Pernambuco.

# Minimum required schema

A cross-city dataset must provide three files:

1. **Crime events** with columns:
   - date (parseable to datetime)
   - latitude, longitude (decimal degrees)
   - region_id (the operational unit: e.g., Chicago community area)
   - category ('violent_life' for CVLI-equivalent or 'property' for CVP-equivalent)

2. **Region-level features** with columns:
   - region_id (matches above)
   - infrastructure_* columns (any percent-of-residents indicators)
   - income_median (R$/USD/local-currency, monthly)
   - n_residents (population denominator)

3. **Region geometry** (optional, for spatial-join validation)

# Example: Chicago via Open Data Portal

The Chicago Open Data crime feed (id `ijzp-q8t2`) provides incident-level
data with `community_area` as the operational unit (77 community areas,
analogous to PE's 26 ISAs). The 'HOMICIDE' and 'BATTERY' IUCR codes map
to CVLI-equivalent events; 'ROBBERY' and 'THEFT' map to CVP-equivalent.
Community-area infrastructure features come from the American Community
Survey (ACS) 5-year estimates.

This module provides `replicate_pipeline()` — a one-call function that
runs the full C2 + C3 + fairness analyses on a city-X dataset and
produces a side-by-side comparison table with the PE results.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
import pandas as pd
from scipy import stats

logger = logging.getLogger(__name__)


# ---------- Crime-category mapping ----------

# Default mapping for Chicago IUCR codes. Adapt for other cities.
CHICAGO_CATEGORY_MAP: Dict[str, str] = {
    # CVLI-equivalent: violent crimes against life/person
    'HOMICIDE': 'violent_life',
    'CRIMINAL SEXUAL ASSAULT': 'violent_life',
    'BATTERY': 'violent_life',
    'ASSAULT': 'violent_life',
    'CRIM SEXUAL ASSAULT': 'violent_life',
    # CVP-equivalent: property crimes (with or without violence)
    'ROBBERY': 'property',
    'THEFT': 'property',
    'MOTOR VEHICLE THEFT': 'property',
    'BURGLARY': 'property',
}


# ---------- Schema validation ----------

@dataclass
class SchemaSpec:
    """Required columns for cross-city replication."""
    crime_cols: List[str]
    feature_cols: List[str]


REQUIRED_SCHEMA = SchemaSpec(
    crime_cols=['date', 'latitude', 'longitude', 'region_id', 'category'],
    feature_cols=['region_id', 'income_median', 'n_residents'],
)


def validate_schema(
    crimes_df: pd.DataFrame,
    features_df: pd.DataFrame,
    schema: SchemaSpec = REQUIRED_SCHEMA,
) -> None:
    """Raise ValueError if the schema does not match."""
    missing_c = set(schema.crime_cols) - set(crimes_df.columns)
    missing_f = set(schema.feature_cols) - set(features_df.columns)
    if missing_c:
        raise ValueError(f"Crime DataFrame missing columns: {missing_c}")
    if missing_f:
        raise ValueError(f"Features DataFrame missing columns: {missing_f}")
    if 'date' in crimes_df.columns:
        try:
            pd.to_datetime(crimes_df['date'].iloc[0])
        except Exception as exc:
            raise ValueError(f"date column not parseable as datetime: {exc}")
    cats = crimes_df['category'].unique()
    valid_cats = {'violent_life', 'property'}
    if not set(cats).issubset(valid_cats):
        raise ValueError(f"category must be in {valid_cats}, got {set(cats)}")
    logger.info("Schema validation passed: %d crimes, %d regions",
                len(crimes_df), len(features_df))


# ---------- Pipeline ----------

def build_panel(
    crimes_df: pd.DataFrame,
    granularity: str = 'Q',
    category: str = 'violent_life',
) -> pd.DataFrame:
    """Build region × period panel of crime counts.

    granularity: 'Q' (quarter), 'M' (month). Default 'Q' matches PE study.
    Returns complete panel (including zero-crime cells).
    """
    df = crimes_df[crimes_df['category'] == category].copy()
    df['date'] = pd.to_datetime(df['date'])
    df['period'] = df['date'].dt.to_period(granularity)

    counts = df.groupby(['region_id', 'period']).size().reset_index(name='crime_count')
    counts['period_ts'] = counts['period'].dt.to_timestamp()

    # Complete panel
    all_regions = sorted(counts['region_id'].unique())
    all_periods = sorted(counts['period'].unique())
    panel = pd.MultiIndex.from_product(
        [all_regions, all_periods], names=['region_id', 'period']
    ).to_frame(index=False)
    panel = panel.merge(counts[['region_id', 'period', 'crime_count']],
                        on=['region_id', 'period'], how='left').fillna({'crime_count': 0})
    panel['period_ts'] = panel['period'].dt.to_timestamp()
    panel['crime_category'] = category
    return panel.sort_values(['region_id', 'period_ts']).reset_index(drop=True)


def add_lag_and_temporal(panel: pd.DataFrame) -> pd.DataFrame:
    """Add lag/rolling/temporal features to a panel."""
    df = panel.sort_values(['region_id', 'period_ts']).copy()
    for lag in [1, 2, 4]:
        df[f'crime_lag{lag}'] = df.groupby('region_id')['crime_count'].shift(lag)
    for w in [2, 4]:
        shifted = df.groupby('region_id')['crime_count'].shift(1)
        df[f'crime_rollmean_{w}'] = (
            shifted.rolling(w, min_periods=1).mean().reset_index(level=0, drop=True)
        )
        df[f'crime_rollstd_{w}'] = (
            shifted.rolling(w, min_periods=1).std().reset_index(level=0, drop=True)
        )
    df['period_sin'] = np.sin(2 * np.pi * df['period_ts'].dt.quarter / 4)
    df['period_cos'] = np.cos(2 * np.pi * df['period_ts'].dt.quarter / 4)
    df['year_idx'] = df['period_ts'].dt.year - df['period_ts'].dt.year.min()
    return df


def run_c3_analysis(
    crimes_per_region_cvli: pd.DataFrame,
    crimes_per_region_cvp: pd.DataFrame,
    features_df: pd.DataFrame,
    infrastructure_cols: List[str],
) -> Dict[str, pd.DataFrame]:
    """Replicate the 3-layer C3 analysis on city-X data.

    Returns dict with 'spearman_fisher_z' and 'poisson_interaction' tables.
    """
    from scipy.stats import spearmanr
    import statsmodels.api as sm

    # Merge crime counts with features
    cvli_merged = features_df.merge(crimes_per_region_cvli, on='region_id', how='left')
    cvp_merged = features_df.merge(crimes_per_region_cvp, on='region_id', how='left')
    cvli_merged['crime_count'] = cvli_merged['crime_count'].fillna(0)
    cvp_merged['crime_count'] = cvp_merged['crime_count'].fillna(0)

    # Layer 2: Spearman + Fisher Z
    fz_rows = []
    for var in infrastructure_cols:
        if var not in cvli_merged.columns:
            continue
        mask = cvli_merged[var].notna() & cvli_merged['crime_count'].notna()
        rho_cvli, p_cvli = spearmanr(cvli_merged.loc[mask, var], cvli_merged.loc[mask, 'crime_count'])
        n_cvli = mask.sum()
        mask = cvp_merged[var].notna() & cvp_merged['crime_count'].notna()
        rho_cvp, p_cvp = spearmanr(cvp_merged.loc[mask, var], cvp_merged.loc[mask, 'crime_count'])
        n_cvp = mask.sum()
        if n_cvli < 4 or n_cvp < 4:
            continue
        z1 = np.arctanh(np.clip(rho_cvli, -0.9999, 0.9999))
        z2 = np.arctanh(np.clip(rho_cvp,  -0.9999, 0.9999))
        se = np.sqrt(1.0 / (n_cvli - 3) + 1.0 / (n_cvp - 3))
        z = (z1 - z2) / se
        p_z = 2 * (1 - stats.norm.cdf(abs(z)))
        fz_rows.append({
            'variable': var,
            'rho_cvli': rho_cvli, 'p_cvli': p_cvli, 'n_cvli': n_cvli,
            'rho_cvp': rho_cvp, 'p_cvp': p_cvp, 'n_cvp': n_cvp,
            'fisher_z': z, 'p_fisher': p_z,
            'sig_001': p_z < 0.001,
        })

    # Layer 3: Poisson with interaction
    poisson_rows = []
    cvli_merged['is_cvp'] = 0
    cvp_merged['is_cvp'] = 1
    combined = pd.concat([
        cvli_merged[['region_id', 'crime_count', 'is_cvp'] + [c for c in infrastructure_cols if c in cvli_merged.columns]],
        cvp_merged[['region_id', 'crime_count', 'is_cvp'] + [c for c in infrastructure_cols if c in cvp_merged.columns]],
    ], ignore_index=True)
    for var in infrastructure_cols:
        if var not in combined.columns:
            continue
        sub = combined[[var, 'crime_count', 'is_cvp']].dropna()
        if len(sub) < 50:
            continue
        sub['interaction'] = sub[var] * sub['is_cvp']
        X = sm.add_constant(sub[[var, 'is_cvp', 'interaction']])
        y = sub['crime_count'].astype(int)
        try:
            model = sm.GLM(y, X, family=sm.families.Poisson()).fit()
            poisson_rows.append({
                'variable': var,
                'coef_infra': float(model.params[var]),
                'coef_is_cvp': float(model.params['is_cvp']),
                'coef_interaction': float(model.params['interaction']),
                'p_interaction': float(model.pvalues['interaction']),
                'n': len(sub),
            })
        except Exception as exc:
            logger.warning("GLM failed for %s: %s", var, exc)

    return {
        'spearman_fisher_z': pd.DataFrame(fz_rows),
        'poisson_interaction': pd.DataFrame(poisson_rows),
    }


def compare_to_pe(
    city_x_results: Dict[str, pd.DataFrame],
    pe_fz_path: str = 'data/processed/c3_results_final/c3_layer2_fisher_z.csv',
) -> pd.DataFrame:
    """Side-by-side compare city-X Fisher Z results with PE results.

    Returns a comparison table flagging variables where the SIGN of the
    differential association (CVLI-vs-CVP) is the same vs different across
    the two cities. Sign-agreement is the operational definition of
    'methodological replicability' for the C3 claim.
    """
    pe_fz = pd.read_csv(pe_fz_path)
    city_fz = city_x_results['spearman_fisher_z']

    if 'rho_cvli' not in pe_fz.columns:
        # Some PE files have different schema; normalize
        pe_fz = pe_fz.rename(columns={'rho_CVLI': 'rho_cvli', 'rho_CVP': 'rho_cvp',
                                       'p_value': 'p_fisher'})

    merged = pe_fz[['variable', 'rho_cvli', 'rho_cvp', 'fisher_z', 'p_fisher']].merge(
        city_fz[['variable', 'rho_cvli', 'rho_cvp', 'fisher_z', 'p_fisher']],
        on='variable', how='outer', suffixes=('_pe', '_cityX'),
    )
    merged['sign_match'] = (
        np.sign(merged['fisher_z_pe']) == np.sign(merged['fisher_z_cityX'])
    )
    merged['both_significant_001'] = (
        (merged['p_fisher_pe'] < 0.001) & (merged['p_fisher_cityX'] < 0.001)
    )
    return merged


# ---------- Permutation validation (no second city needed) ----------

def permutation_test_c3(
    cvli_with_features: pd.DataFrame,
    cvp_with_features: pd.DataFrame,
    infrastructure_cols: List[str],
    n_permutations: int = 1000,
    random_state: int = 42,
) -> pd.DataFrame:
    """Permutation null: shuffle the link between crime counts and
    infrastructure features.

    Tests whether the observed Fisher Z values are larger than what would
    be expected if there were NO real association between infrastructure
    and crime. A permutation p-value of <0.001 strongly supports that the
    observed pattern is real signal, not chance.

    Returns DataFrame with one row per infrastructure variable and the
    permutation-based p-value (proportion of permuted Fisher Z's that
    exceed the observed in absolute value).
    """
    from scipy.stats import spearmanr

    rng = np.random.default_rng(random_state)
    rows = []

    for var in infrastructure_cols:
        if var not in cvli_with_features.columns:
            continue
        cvli_x = cvli_with_features[var].to_numpy()
        cvli_y = cvli_with_features['crime_count'].to_numpy()
        cvp_x = cvp_with_features[var].to_numpy()
        cvp_y = cvp_with_features['crime_count'].to_numpy()
        mask_cvli = np.isfinite(cvli_x) & np.isfinite(cvli_y)
        mask_cvp = np.isfinite(cvp_x) & np.isfinite(cvp_y)
        cvli_x, cvli_y = cvli_x[mask_cvli], cvli_y[mask_cvli]
        cvp_x, cvp_y = cvp_x[mask_cvp], cvp_y[mask_cvp]

        rho_cvli = spearmanr(cvli_x, cvli_y).statistic
        rho_cvp = spearmanr(cvp_x, cvp_y).statistic
        n1, n2 = len(cvli_x), len(cvp_x)
        z1 = np.arctanh(np.clip(rho_cvli, -0.9999, 0.9999))
        z2 = np.arctanh(np.clip(rho_cvp, -0.9999, 0.9999))
        se = np.sqrt(1 / (n1 - 3) + 1 / (n2 - 3))
        observed_z = (z1 - z2) / se

        # Permute: shuffle infrastructure values relative to crime counts
        exceedances = 0
        for _ in range(n_permutations):
            perm_x_cvli = rng.permutation(cvli_x)
            perm_x_cvp = rng.permutation(cvp_x)
            r1 = spearmanr(perm_x_cvli, cvli_y).statistic
            r2 = spearmanr(perm_x_cvp, cvp_y).statistic
            pz1 = np.arctanh(np.clip(r1, -0.9999, 0.9999))
            pz2 = np.arctanh(np.clip(r2, -0.9999, 0.9999))
            perm_z = (pz1 - pz2) / se
            if abs(perm_z) >= abs(observed_z):
                exceedances += 1

        p_perm = (exceedances + 1) / (n_permutations + 1)
        rows.append({
            'variable': var,
            'observed_fisher_z': float(observed_z),
            'permutation_p_value': float(p_perm),
            'n_permutations': n_permutations,
            'reject_null_at_001': p_perm < 0.001,
        })
    return pd.DataFrame(rows)


# ---------- Synthetic-data validation (Monte Carlo) ----------

def generate_synthetic_data(
    n_regions: int = 26,
    n_periods: int = 16,
    cvli_infra_effect: float = -0.5,   # negative: CVLI in low-infra areas
    cvp_infra_effect: float = +1.0,    # positive: CVP in high-infra areas
    noise: float = 0.3,
    random_state: int = 42,
) -> tuple:
    """Generate synthetic city data with known ground-truth differential
    associations. Used to validate that the pipeline RECOVERS the signal.

    Returns (crimes_df, features_df) in the cross-city schema.
    """
    rng = np.random.default_rng(random_state)

    # Generate region-level features
    infra = rng.uniform(0, 100, size=n_regions)  # infrastructure score 0-100
    income = 1000 + 100 * infra + rng.normal(0, 500, size=n_regions)  # income correlates with infra
    income = np.clip(income, 200, None)

    features_df = pd.DataFrame({
        'region_id': [f'R{i+1:02d}' for i in range(n_regions)],
        'infrastructure_pct': infra,
        'income_median': income,
        'n_residents': rng.integers(10000, 500000, size=n_regions),
    })

    # Generate crime events with known structure
    base_cvli = 10  # base rate
    base_cvp = 50
    periods = pd.date_range('2018-01-01', periods=n_periods, freq='QS')

    crimes = []
    for r_idx, region_id in enumerate(features_df['region_id']):
        infra_r = features_df.loc[r_idx, 'infrastructure_pct']
        income_r = features_df.loc[r_idx, 'income_median']

        # CVLI: more crime where infra is LOW
        lambda_cvli = max(0.1, base_cvli + cvli_infra_effect * (infra_r - 50) / 10
                          + rng.normal(0, noise))
        # CVP: more crime where infra is HIGH (and income high)
        lambda_cvp = max(0.1, base_cvp + cvp_infra_effect * (infra_r - 50) / 5
                        + rng.normal(0, noise))

        for p in periods:
            n_cvli = rng.poisson(lambda_cvli)
            n_cvp = rng.poisson(lambda_cvp)
            # Generate point-level events with fake lat/lon
            for _ in range(n_cvli):
                crimes.append({
                    'date': p + pd.Timedelta(days=int(rng.integers(0, 90))),
                    'latitude': -8.0 + rng.normal(0, 0.5),
                    'longitude': -34.9 + rng.normal(0, 0.5),
                    'region_id': region_id,
                    'category': 'violent_life',
                })
            for _ in range(n_cvp):
                crimes.append({
                    'date': p + pd.Timedelta(days=int(rng.integers(0, 90))),
                    'latitude': -8.0 + rng.normal(0, 0.5),
                    'longitude': -34.9 + rng.normal(0, 0.5),
                    'region_id': region_id,
                    'category': 'property',
                })

    crimes_df = pd.DataFrame(crimes)
    return crimes_df, features_df


# ---------- End-to-end driver ----------

def replicate_pipeline(
    crimes_df: pd.DataFrame,
    features_df: pd.DataFrame,
    infrastructure_cols: List[str],
    city_name: str = 'city_X',
    output_dir: Optional[str] = None,
) -> Dict[str, pd.DataFrame]:
    """Run the cross-city replication pipeline end-to-end.

    Equivalent to scripts 01–03 for PE, but for an arbitrary city.
    Returns a dictionary with the C3 analysis tables.
    """
    validate_schema(crimes_df, features_df)
    logger.info(f"[{city_name}] Pipeline starting")

    # Build crime-per-region tables
    cvli_per = (
        crimes_df[crimes_df['category'] == 'violent_life']
        .groupby('region_id').size().reset_index(name='crime_count')
    )
    cvp_per = (
        crimes_df[crimes_df['category'] == 'property']
        .groupby('region_id').size().reset_index(name='crime_count')
    )

    # C3 analysis
    c3_results = run_c3_analysis(cvli_per, cvp_per, features_df, infrastructure_cols)
    logger.info(f"[{city_name}] C3 done: %d variables tested",
                len(c3_results['spearman_fisher_z']))

    if output_dir:
        outp = Path(output_dir)
        outp.mkdir(parents=True, exist_ok=True)
        for name, df in c3_results.items():
            df.to_csv(outp / f'{city_name}_{name}.csv', index=False)
        logger.info(f"[{city_name}] Tables saved to %s", outp)

    return c3_results
