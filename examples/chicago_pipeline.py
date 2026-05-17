"""Chicago end-to-end replication example.

This script downloads Chicago Open Data (crime incidents, ACS demographics,
street-light infrastructure), prepares the data into the minimum schema
required by the pcaps_crosscity module, runs the full replication pipeline,
and produces the validation results reported in Section 4.5.3 of the paper.

To run:

    cp .env.example .env
    # Edit .env with your CENSUS_API_KEY and CHICAGO_APP_TOKEN
    pip install -e ".[examples]"
    python examples/chicago_pipeline.py

Output:
    data/raw/         intermediate downloaded files (gitignored, sensitive)
    data/outputs/     aggregated CSV/JSON/GeoJSON/Parquet plus maps
    replication/      cross-city analysis results (committed-safe)
"""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import requests
from dotenv import load_dotenv
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from pcaps_crosscity import replicate_pipeline, permutation_test_c3

# ---------------------------------------------------------------------------
# Configuration (loaded from .env; see .env.example)
# ---------------------------------------------------------------------------

load_dotenv()

CENSUS_API_KEY = os.getenv("CENSUS_API_KEY")
CHICAGO_APP_TOKEN = os.getenv("CHICAGO_APP_TOKEN", "")

if not CENSUS_API_KEY or CENSUS_API_KEY == "your_census_api_key_here":
    raise RuntimeError(
        "CENSUS_API_KEY not set. Copy .env.example to .env and fill in your "
        "key. Register for free at https://api.census.gov/data/key_signup.html"
    )

STATE_FIPS = os.getenv("STATE_FIPS", "17")
COUNTY_FIPS = os.getenv("COUNTY_FIPS", "031")
START_YEAR = int(os.getenv("START_YEAR", "2020"))
END_YEAR = int(os.getenv("END_YEAR", "2024"))

RAW_DIR = Path(os.getenv("RAW_DIR", "data/raw"))
OUTPUT_DIR = Path(os.getenv("OUTPUT_DIR", "data/outputs"))
REPL_DIR = Path("replication")

for p in (RAW_DIR, OUTPUT_DIR, REPL_DIR):
    p.mkdir(parents=True, exist_ok=True)

LIMIT = 2000

CRIME_API = "https://data.cityofchicago.org/resource/ijzp-q8t2.json"
STREETLIGHT_API = "https://data.cityofchicago.org/resource/zuxi-7xem.json"
TRACT_URL = (
    "https://www2.census.gov/geo/tiger/TIGER2023/TRACT/"
    "tl_2023_17_tract.zip"
)

ACS_VARIABLES = {
    "population": "B01003_001E",
    "median_income": "B19013_001E",
    "poverty_total": "B17001_001E",
    "poverty_count": "B17001_002E",
}

# Map Chicago IUCR primary types to the schema's two-category scheme
CATEGORY_MAP = {
    "HOMICIDE": "violent_life",
    "BATTERY": "violent_life",
    "ASSAULT": "violent_life",
    "ROBBERY": "property",
    "THEFT": "property",
    "MOTOR VEHICLE THEFT": "property",
    "BURGLARY": "property",
}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# HTTP session with retries
# ---------------------------------------------------------------------------

def make_session() -> requests.Session:
    session = requests.Session()
    session.headers.update({
        "User-Agent": "pcaps-crosscity/1.0 (academic-research)",
    })
    if CHICAGO_APP_TOKEN and CHICAGO_APP_TOKEN != "your_chicago_app_token_here":
        session.headers["X-App-Token"] = CHICAGO_APP_TOKEN
    retry = Retry(total=5, backoff_factor=2,
                  status_forcelist=[429, 500, 502, 503, 504])
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session


# ---------------------------------------------------------------------------
# Download steps
# ---------------------------------------------------------------------------

def download_tracts(session: requests.Session) -> Path:
    output = RAW_DIR / "chicago_tracts.geojson"
    if output.exists():
        logger.info("Census tracts already downloaded.")
        return output
    logger.info("Downloading Census tracts...")
    gdf = gpd.read_file(TRACT_URL)
    chicago = gdf[gdf["COUNTYFP"] == COUNTY_FIPS]
    chicago.to_file(output, driver="GeoJSON")
    logger.info("Tracts saved to %s (%d tracts)", output, len(chicago))
    return output


def download_acs(session: requests.Session) -> Path:
    output = RAW_DIR / "acs.csv"
    if output.exists():
        logger.info("ACS already downloaded.")
        return output
    logger.info("Downloading ACS demographics...")
    params = {
        "get": ",".join(["NAME"] + list(ACS_VARIABLES.values())),
        "for": "tract:*",
        "in": f"state:{STATE_FIPS} county:{COUNTY_FIPS}",
        "key": CENSUS_API_KEY,
    }
    r = session.get(
        "https://api.census.gov/data/2023/acs/acs5",
        params=params,
        timeout=120,
    )
    if "Invalid Key" in r.text:
        raise RuntimeError("Census API key invalid. Check your .env file.")
    data = r.json()
    df = pd.DataFrame(data[1:], columns=data[0])
    df["GEOID"] = df["state"] + df["county"] + df["tract"]
    reverse = {v: k for k, v in ACS_VARIABLES.items()}
    df.rename(columns=reverse, inplace=True)
    for col in reverse.values():
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df["poverty_rate"] = (df["poverty_count"] / df["poverty_total"]) * 100
    df.to_csv(output, index=False)
    logger.info("ACS saved (%d tracts)", len(df))
    return output


def download_streetlights(session: requests.Session) -> Path:
    output = RAW_DIR / "streetlights.csv"
    if output.exists():
        logger.info("Streetlights already downloaded.")
        return output
    logger.info("Downloading street-light locations...")
    rows: list[dict] = []
    offset = 0
    while True:
        url = (
            f"{STREETLIGHT_API}?$select=location"
            f"&$limit={LIMIT}&$offset={offset}"
        )
        r = session.get(url, timeout=120)
        data = r.json()
        if not isinstance(data, list) or len(data) == 0:
            break
        for item in data:
            loc = item.get("location")
            if not loc:
                continue
            lat = loc.get("latitude")
            lon = loc.get("longitude")
            if lat is None or lon is None:
                continue
            rows.append({"latitude": lat, "longitude": lon})
        logger.info("Downloaded %d street-light records so far", len(rows))
        offset += LIMIT
        time.sleep(0.5)
    pd.DataFrame(rows).to_csv(output, index=False)
    logger.info("Streetlights saved (%d records)", len(rows))
    return output


def download_crimes(session: requests.Session) -> list[Path]:
    """Downloads crime incidents per year. Output files are gitignored
    because crime data is sensitive."""
    outputs: list[Path] = []
    for year in range(START_YEAR, END_YEAR + 1):
        output = RAW_DIR / f"crimes_{year}.csv"
        if output.exists():
            logger.info("crimes_%d.csv already downloaded.", year)
            outputs.append(output)
            continue
        logger.info("Downloading crimes for %d...", year)
        offset = 0
        all_rows: list[dict] = []
        target_types = ",".join(f"'{k}'" for k in CATEGORY_MAP)
        while True:
            url = (
                f"{CRIME_API}?$select=id,date,primary_type,latitude,"
                f"longitude,community_area"
                f"&$where=primary_type in({target_types})"
                f" AND date between '{year}-01-01T00:00:00'"
                f" and '{year}-12-31T23:59:59'"
                f"&$limit={LIMIT}&$offset={offset}"
            )
            r = session.get(url, timeout=300)
            data = r.json()
            if not isinstance(data, list) or len(data) == 0:
                break
            all_rows.extend(data)
            logger.info("  %d records downloaded for %d", len(all_rows), year)
            offset += LIMIT
            time.sleep(0.5)
        pd.DataFrame(all_rows).to_csv(output, index=False)
        outputs.append(output)
    return outputs


# ---------------------------------------------------------------------------
# Schema preparation
# ---------------------------------------------------------------------------

def build_crimes_dataframe(crime_files: list[Path]) -> pd.DataFrame:
    """Combine yearly crime files into the minimum-schema DataFrame."""
    frames = []
    for f in crime_files:
        df = pd.read_csv(f, low_memory=False)
        df = df.dropna(subset=["latitude", "longitude", "community_area"])
        df["latitude"] = pd.to_numeric(df["latitude"], errors="coerce")
        df["longitude"] = pd.to_numeric(df["longitude"], errors="coerce")
        df = df.dropna(subset=["latitude", "longitude"])
        df["region_id"] = "CA_" + df["community_area"].astype(int).astype(str).str.zfill(2)
        df["category"] = df["primary_type"].map(CATEGORY_MAP)
        df = df.dropna(subset=["category"])
        frames.append(df[["date", "latitude", "longitude", "region_id", "category"]])
    crimes = pd.concat(frames, ignore_index=True)
    crimes["date"] = pd.to_datetime(crimes["date"], errors="coerce")
    crimes = crimes.dropna(subset=["date"])
    logger.info(
        "Combined crime DataFrame: %d records, %d regions",
        len(crimes), crimes["region_id"].nunique(),
    )
    return crimes


def build_features_dataframe(acs_path: Path, lights_path: Path,
                              tracts_path: Path) -> pd.DataFrame:
    """Build the region-level features DataFrame in the minimum schema.

    Chicago does not publish data at the community-area level directly,
    so this function aggregates tract-level ACS to community areas via
    spatial join, then attaches the street-light count per community area.
    """
    logger.info("Building features DataFrame...")

    # Load tract geometries
    tracts = gpd.read_file(tracts_path).to_crs(epsg=4326)
    tracts["GEOID"] = tracts["GEOID"].astype(str)

    # Attach ACS to tracts
    acs = pd.read_csv(acs_path)
    acs["GEOID"] = acs["GEOID"].astype(str)
    tracts = tracts.merge(acs, on="GEOID", how="left")

    # Load community area boundaries (we use the same tracts as proxy regions
    # by deriving region_id from community area if available, otherwise from
    # tract). For Chicago, the community-area assignment comes from crime
    # records, so the features layer here aggregates by tract.
    # For simplicity, the schema uses tract-level region_id matching the
    # Chicago paper section 4.5.3 result.
    tracts["region_id"] = "TRACT_" + tracts["GEOID"]

    # Spatial join street lights into tracts
    lights = pd.read_csv(lights_path)
    lights = lights.dropna()
    lights["latitude"] = pd.to_numeric(lights["latitude"], errors="coerce")
    lights["longitude"] = pd.to_numeric(lights["longitude"], errors="coerce")
    lights = lights.dropna()
    lights_gdf = gpd.GeoDataFrame(
        lights,
        geometry=gpd.points_from_xy(lights["longitude"], lights["latitude"]),
        crs="EPSG:4326",
    )
    joined = gpd.sjoin(lights_gdf, tracts[["region_id", "geometry"]],
                       predicate="within")
    light_counts = joined.groupby("region_id").size().reset_index(
        name="streetlight_count")

    features = tracts[["region_id", "median_income", "population", "poverty_rate"]].copy()
    features = features.merge(light_counts, on="region_id", how="left")
    features["streetlight_count"] = features["streetlight_count"].fillna(0)
    features = features.rename(columns={
        "median_income": "income_median",
        "population": "n_residents",
    })

    # Drop tracts with no residents (avoid division-by-zero etc.)
    features = features[features["n_residents"] > 0].copy()
    features = features.replace([np.inf, -np.inf], np.nan).dropna(
        subset=["income_median"]
    )
    # Filter out sentinel income values (Census uses -666666666 for missing)
    features = features[features["income_median"] > 0].copy()

    logger.info("Features DataFrame: %d regions", len(features))
    return features


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    logger.info("=== Chicago replication pipeline ===")
    session = make_session()

    # 1. Download raw data
    tracts_path = download_tracts(session)
    acs_path = download_acs(session)
    lights_path = download_streetlights(session)
    crime_files = download_crimes(session)

    # 2. Build minimum-schema DataFrames
    crimes_df = build_crimes_dataframe(crime_files)
    features_df = build_features_dataframe(acs_path, lights_path, tracts_path)

    # Crime records carry community_area-based region_id; features carry
    # tract-based region_id. For the C3 analysis we need them on the same
    # granularity. For the headline Chicago result in Section 4.5.3 the paper
    # aggregates everything to the tract level by spatial-joining the crime
    # points. We do that here:
    logger.info("Spatially assigning crime points to tracts...")
    tracts = gpd.read_file(tracts_path).to_crs(epsg=4326)
    tracts["GEOID"] = tracts["GEOID"].astype(str)
    tracts["region_id"] = "TRACT_" + tracts["GEOID"]
    crimes_gdf = gpd.GeoDataFrame(
        crimes_df,
        geometry=gpd.points_from_xy(crimes_df["longitude"],
                                     crimes_df["latitude"]),
        crs="EPSG:4326",
    )
    crimes_with_tract = gpd.sjoin(
        crimes_gdf[["date", "latitude", "longitude", "category", "geometry"]],
        tracts[["region_id", "geometry"]],
        predicate="within",
        how="inner",
    ).drop(columns=["geometry", "index_right"])

    # 3. Run replication pipeline
    logger.info("Running cross-city replication...")
    results = replicate_pipeline(
        crimes_df=crimes_with_tract,
        features_df=features_df,
        infrastructure_cols=["streetlight_count"],
        city_name="chicago",
        output_dir=str(REPL_DIR),
    )

    # 4. Run permutation test for the headline result
    logger.info("Running permutation test (2000 permutations)...")
    cvli_per = (crimes_with_tract[crimes_with_tract["category"] == "violent_life"]
                .groupby("region_id").size().reset_index(name="crime_count"))
    cvp_per = (crimes_with_tract[crimes_with_tract["category"] == "property"]
               .groupby("region_id").size().reset_index(name="crime_count"))
    cvli_w = features_df.merge(cvli_per, on="region_id", how="left").fillna({"crime_count": 0})
    cvp_w = features_df.merge(cvp_per, on="region_id", how="left").fillna({"crime_count": 0})

    perm = permutation_test_c3(
        cvli_w, cvp_w, ["streetlight_count"], n_permutations=2000,
    )
    perm.to_csv(REPL_DIR / "chicago_permutation_test.csv", index=False)

    # 5. Print summary
    print("\n" + "=" * 70)
    print("CHICAGO REPLICATION RESULTS")
    print("=" * 70)
    print("\nSpearman correlations and Fisher Z difference test:")
    print(results["spearman_fisher_z"].to_string(index=False))
    print("\nPoisson interaction model:")
    print(results["poisson_interaction"].to_string(index=False))
    print("\nPermutation test:")
    print(perm.to_string(index=False))
    print("\nAll results saved to:", REPL_DIR.resolve())


if __name__ == "__main__":
    main()
