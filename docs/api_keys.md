# Obtaining API keys

The Chicago example pipeline calls two public APIs that require (or strongly encourage) authentication. Both are **free** and the registration takes under five minutes.

## 1. US Census Bureau API key

The pipeline downloads American Community Survey (ACS) 5-year estimates through the Census Bureau API.

**Steps:**

1. Open https://api.census.gov/data/key_signup.html
2. Fill in:
   - Organization Name: your university or research group
   - First Name / Last Name: yours
   - Email: institutional preferred
3. Read and accept the terms.
4. Click **Request Key**.
5. The key arrives by email within minutes. Copy it into your `.env`:

```bash
CENSUS_API_KEY=abcdef1234567890abcdef1234567890abcdef12
```

The key has no rate limits for normal academic use.

## 2. Chicago Open Data app token (recommended)

The City of Chicago Open Data portal serves both crime incidents and infrastructure (street lights, bus stops, etc.) through the Socrata Open Data API (SODA).

**Anonymous use is allowed** but rate-limited. For the Chicago example, which downloads several years of crime data, a registered app token is strongly recommended (and still free).

**Steps:**

1. Open https://data.cityofchicago.org/signup
2. Create a free account (any email).
3. Once logged in, go to https://data.cityofchicago.org/profile/edit/developer_settings
4. Click **Create New App Token**.
5. Fill in the application name (e.g., "pcaps-crosscity-replication") and a short description.
6. Copy the generated app token into your `.env`:

```bash
CHICAGO_APP_TOKEN=AbCdEfGhIjKlMnOpQrStUvWxYz
```

If you skip this step, the pipeline still runs but will be slower for large downloads and may hit transient rate-limit errors.

## 3. Verifying your keys

Once your `.env` is filled in:

```bash
python -c "import os; from dotenv import load_dotenv; load_dotenv(); print('Census OK:', bool(os.getenv('CENSUS_API_KEY'))); print('Chicago OK:', bool(os.getenv('CHICAGO_APP_TOKEN')))"
```

Expected output:

```
Census OK: True
Chicago OK: True
```

If either reports `False`, double-check the `.env` file is in the project root and the variable names match exactly (no quotes around the values).

## Security notes

- The `.env` file is listed in `.gitignore` and will **not** be committed to the repository. Never edit `.env.example` directly with your real keys; that file is the public template.
- If you accidentally commit a key, **rotate it immediately**:
  - Census: request a new key (the old one is not automatically revoked, but you can stop using it).
  - Chicago: log in, go back to Developer Settings, delete the old token, and create a new one.
