# Seekr

Seekr is a personal-first, Python-based job matching and application assistant.
It finds relevant listings, explains matches, helps tailor CVs and cover letters,
and tracks applications. It never submits applications automatically.

## Status

The MVP backend is implemented through the FastAPI API, matching pipeline,
training script, tailoring service, evaluation helpers, and internal analytics.
Next.js is intentionally not included yet.

| Area | Implemented |
|---|---|
| Infrastructure | PostgreSQL 16 + pgvector, Redis, Docker Compose, Celery worker/Beat |
| Schema | SQLAlchemy models and initial Alembic migration |
| Ingestion | Adzuna, Greenhouse, Lever, and Ashby public job-board connectors, manual and scheduled ingestion |
| Processing | Cleaning, deduplication, alias skill extraction |
| Matching | Cached embeddings, pgvector retrieval, heuristic scorer |
| Ranking | Grouped LightGBM LambdaRank training script |
| API | Auth, profiles, searchable job listings, explainable matches, CV text preview and parsing, application history and reminders, feedback, privacy |
| Tailoring | Evidence-validated job-specific suggestions, editable UK-style CV drafts, Word export |
| Analytics | Jupyter EDA/evaluation notebook and Streamlit dashboard |

## Architecture

- `backend/app/models` — SQLAlchemy entities
- `backend/app/api` — FastAPI routes and Pydantic schemas
- `backend/app/connectors` — source-specific job ingestion
- `backend/app/tasks.py` and `backend/app/celery_app.py` — scheduled ingestion task and daily Celery Beat schedule
- `backend/app/pipeline` — cleaning, deduplication, and skill extraction
- `backend/app/services` — embeddings, CV parsing, storage, and tailoring
- `backend/app/matching.py` — job-relevant heuristic features and score
- `backend/scripts/train_reranker.py` — grouped ranking model training
- `backend/app/evaluation.py` — ranking and descriptive audit-gap metrics
- `backend/app/analytics/dashboard.py` — internal Streamlit dashboard
- `backend/notebooks/job_matching_eda.ipynb` — EDA and evaluation notebook
- `frontend/` — responsive same-origin browser UI served by FastAPI, with job search, match explanations, application reminders, and CV profile review

## Local prerequisites

- Windows PowerShell or a POSIX shell
- Python 3.12
- Docker with Docker Compose
- PostgreSQL and Redis are supplied by Compose

## Environment setup

Copy `.env.example` to `.env`. Do not commit `.env`.

Generate the Fernet encryption key with:

```powershell
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Set `PII_ENCRYPTION_KEY`, `EMAIL_LOOKUP_SECRET`, and `JWT_SECRET` to separate,
strong values. The email and JWT values must be at least 32 characters.

Create a virtual environment and install dependencies:

```powershell
python -m venv .venv
.\\.venv\\Scripts\\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r backend/requirements.txt
```

The unified requirements file includes the API, ML, training, analytics, and
test dependencies. It is larger than a base-API-only install; `/matches` has
the sentence-transformer dependencies available without a separate install.

Start PostgreSQL and Redis:

```powershell
docker compose up -d db redis
docker compose ps
```

Apply the migration from the repository root:

```powershell
alembic -c backend/alembic.ini upgrade head
```

Run the API:

```powershell
$env:PYTHONPATH="backend"
uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000` for the responsive web UI or
`http://127.0.0.1:8000/docs` for the API docs in development mode. UI sign-in
uses the JSON `POST /auth/login` endpoint with an email and password. Email
lookup is trimmed and case-insensitive; registration and login return the same
generic invalid-credentials message. Set `APP_ENV=production` to disable
interactive API documentation.

The UI includes match exploration with in-app job details, feedback, application
tracking, profile preferences, encrypted CV uploads, local CV text previews,
and explicit-consent CV parsing and job-specific UK-style tailoring. Tailored
drafts can be edited in the browser and exported as Word documents; review all
claims before using them.
The bearer token is held in the browser tab's session storage and is cleared on
sign-out.

### Ingest public job listings

For a one-time import, configure Adzuna credentials or public Greenhouse, Lever,
or Ashby board mappings in the repository's local `.env`, install the unified
dependencies for job embeddings, then run this command from PowerShell:

```powershell
python -m pip install -r backend/requirements.txt
$env:PYTHONPATH = (Resolve-Path backend).Path
python backend/scripts/ingest_jobs.py --query "data scientist" --location "London" --pages 2
```

The command uses every configured source by default. To choose sources
explicitly, pass `--sources greenhouse lever ashby` (or include `adzuna` if
configured). Adzuna needs
`ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, and `ADZUNA_COUNTRY` (`gb` for the UK).
Greenhouse, Lever, and Ashby each need a JSON environment mapping of public
board slug to company name. Listings are cleaned, deduplicated, skill-tagged,
embedded, and upserted into PostgreSQL.

### Schedule daily ingestion

Scheduled imports use Celery with Redis as the broker. Add an explicit search
list and the desired configured sources to `.env`:

```dotenv
JOB_INGEST_SEARCHES=[{"query":"data engineer","location":"London"},{"query":"data analyst","location":"London"}]
JOB_INGEST_SOURCES=greenhouse,lever,ashby
JOB_INGEST_PAGES=2
JOB_INGEST_HOUR_UTC=8
JOB_INGEST_MINUTE_UTC=0
CELERY_BROKER_URL=redis://localhost:6379/0
```

The search setting must be valid JSON. `JOB_INGEST_SOURCES` accepts
comma-separated `greenhouse`, `adzuna`, `lever`, and `ashby` values. Pages are
limited to 1–10; the daily schedule uses UTC. Scheduled ingestion raises a configuration error
when no searches are supplied rather than silently doing nothing.

Start Redis and PostgreSQL with `docker compose up -d db redis`. In two separate
PowerShell windows, start the worker and Beat scheduler from the repository root:

```powershell
$env:PYTHONPATH = (Resolve-Path backend).Path
python -m celery -A app.celery_app:celery_app worker --pool=solo --loglevel=INFO
```

```powershell
$env:PYTHONPATH = (Resolve-Path backend).Path
python -m celery -A app.celery_app:celery_app beat --loglevel=INFO
```

Install the unified dependencies before running the worker. The scheduler
only fetches public listings from the configured sources; it does not apply to
jobs or send user data to job boards.

After ingestion, add skills or target job titles in **Your profile** and refresh
matches. Matching returns no results until both jobs have been ingested and the
profile has at least one skill or target title.

Run the analytics dashboard:

```powershell
$env:PYTHONPATH="backend"
streamlit run backend/app/analytics/dashboard.py
```

Open `backend/notebooks/job_matching_eda.ipynb` in Jupyter or VS Code. Set
`SEEKR_EVALUATION_CSV` only when a local, labeled evaluation CSV is available.

## External integrations

Adzuna requires `ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, and a two-letter
`ADZUNA_COUNTRY`. Greenhouse requires `GREENHOUSE_BOARDS` as JSON mapping board
tokens to company names, for example `{"example":"Example Ltd"}`. Lever and
Ashby use their public job-board APIs and require `LEVER_BOARDS` and
`ASHBY_BOARDS`, respectively; each is a JSON mapping of the public board slug to
the company name, such as `{"example":"Example Ltd"}`. Lever's optional
`LEVER_REGION` is `global` (default) or `eu`. Add the configured providers you
want to query to `JOB_INGEST_SOURCES`, for example
`JOB_INGEST_SOURCES=greenhouse,lever,ashby`. Connector calls must respect source
terms and rate limits. See the [Lever Postings API](https://github.com/Lever/postings-api)
and [Ashby Job Postings API](https://developers.ashbyhq.com/docs/public-job-posting-api)
documentation for locating public board slugs.

CV parsing and tailoring use OpenRouter's OpenAI-compatible Chat Completions API
and require `OPENROUTER_API_KEY` and `OPENROUTER_MODEL`. Use an OpenRouter model slug,
such as `anthropic/claude-sonnet-4.5`. Put the key in the local, untracked `.env`;
never commit or paste it into source code.
CV parsing and tailoring are opt-in. The tailoring API sends structured CV facts
and the selected job description to OpenRouter only after explicit consent.
Missing parser configuration returns 503; upstream parsing failures return 502
with a sanitized explanation of common request, access, credit, model, or
rate-limit failures.

Never place third-party job-site passwords in this repository or user database.

## Testing

Run the complete test suite:

```powershell
$env:PYTHONPATH="backend"
python -m pytest backend/tests -q
```

### Live PostgreSQL and Redis smoke tests

The opt-in smoke tests perform read-only checks against a local PostgreSQL
database and Redis instance. Start the Compose services, confirm they are
healthy, then run the checks:

```powershell
docker compose up -d db redis
docker compose ps
$env:PYTHONPATH = (Resolve-Path backend).Path
$env:SEEKR_RUN_LIVE_SMOKE = "1"
python -m pytest backend/tests/integration/test_live_services.py -q
```

PostgreSQL connection details come from `SEEKR_LIVE_DATABASE_URL` or the local
`.env` `DATABASE_URL`; Redis uses `SEEKR_LIVE_REDIS_URL`, then
`CELERY_BROKER_URL`, then `redis://localhost:6379/0`. These tests verify
connectivity, the `vector` extension, required tables, current Alembic
revision, and Redis `PING`; they do not modify database rows or schema. They are
skipped in the normal test suite.

Generate the migration as static SQL:

```powershell
alembic -c backend/alembic.ini upgrade head --sql
```

## Evaluation data format

The ranking scripts and evaluator expect these CSV columns:

```text
user_id,job_id,label,score
```

Labels are ordinal integers from 0 to 4. `user_id` groups and splits validation;
it is not a model feature. `MATCH_FEATURE_NAMES` is the enforced allowlist.

An optional `audit_group` column may be used for aggregate descriptive fairness
analysis. Audit groups must not be model features. The project must not include
names, photos, or age proxies in matching features.

## Privacy, consent, and deletion

- PII and CV data use Fernet encryption; email lookup uses HMAC-SHA256.
- CV parsing and tailoring require a stored consent version and timestamp.
- `/account/export` returns account data and CV download references.
- `/account` deletion removes the account and attempts encrypted CV file cleanup.
- Key rotation and database backup encryption require an operational plan.
- Account deletion should be tested with object storage and database backup policy
  before production use.

## Legal and safety boundaries

Only use documented, permitted APIs or public feeds. The MVP excludes LinkedIn and
Indeed scraping and never stores candidate job-site passwords.

Job-source terms, copyright, data retention, personal-data minimization, and
cross-border transfer obligations should be reviewed for the deployment country.
Matching explanations and tailoring outputs must be reviewed by the user; generated
text is not automatically submitted.

## Roadmap

### Near term

- Live database and Docker smoke tests
- GitHub Actions CI for tests and offline migration checks
- Source scheduling with Celery and Redis
- Persistent digest queue and email provider
- Daily/weekly job ingestion cadence
- Lightweight ingestion and API logging dashboard

### Later

- Next.js public frontend
- Salary quantile estimation
- Calibrated LightGBM deployment after sufficient feedback labels
- ESCO taxonomy integration
- MLflow experiment tracking
- SHAP explanations and bias monitoring
- Key rotation, secret manager, and object storage
- GDPR rights workflows and retention automation
- Production authentication hardening and rate limiting
- Postgres backup, restore, and disaster recovery procedures
