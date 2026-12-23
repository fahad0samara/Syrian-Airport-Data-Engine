# Deployment — read-only serving with Docker

The public face of the project is a **read-only** FastAPI app (Arabic RTL
dashboard, route map, JSON/GeoJSON API, dataset exports). It is packaged
as an immutable Docker image carrying a curated data snapshot. Ingestion
is separate: GitHub Actions refreshes data daily and accumulates state on
the `data/daily` branch; publishing newer data means building a new image.

## Quick start (local trial)

```bash
docker compose up --build
# dashboard:  http://127.0.0.1:8000/
# health:     http://127.0.0.1:8000/health
# route map data: http://127.0.0.1:8000/api/geo/routes
```

Without Compose:

```bash
docker build -t syrian-airport-data-engine .
docker run --rm -p 8000:8000 syrian-airport-data-engine
```

## What is in the image

| Piece | Size (approx.) | Why |
|---|---|---|
| `src/`, `static/`, `reference/` | < 1 MB | code, dashboards, airport reference |
| `data/damascus_airport.db` | 11 MB | operational serving DB |
| `data/processed/` | 11 MB | primary CSV/JSON exports the API reads |
| `reports/*.csv`, `reports/*.json` | 7 MB | coverage/quality/audit datasets the API serves |
| **Data snapshot total** | **~30 MB** | vs ~116 MB for the full `data/` tree |

Excluded by `.dockerignore` and never copied: `data/raw/`, all backup and
staging databases, the frozen baseline DB, report PDFs/markdown, tests,
docs and scripts. The container runs as a non-root user, and Compose runs
it with a read-only filesystem (`/tmp` tmpfs only), all capabilities
dropped and `no-new-privileges`.

No secrets are in the image. `AVIATIONSTACK_KEY` is ingestion-only and is
not needed (and must not be provided) to serve.

## Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `PORT` | `8000` | Port Uvicorn binds inside the container. Most hosting platforms inject this; Compose fixes it to 8000 and maps `HOST_PORT` outside. |
| `WEB_CONCURRENCY` | `1` | Uvicorn workers. SQLite read-only serving needs few; raise only with load evidence. |
| `ALLOWED_ORIGINS` | localhost dev origins | Comma-separated trusted CORS origins. **Set this to your real origin(s) in production**, e.g. `ALLOWED_ORIGINS=https://example.com`. The API is GET-only with no credentials, so this is defense in depth, not authentication. |

## API docs exposure (`/docs`, `/redoc`, `/openapi.json`)

Decision, documented rather than accidental: FastAPI's interactive docs are
**left enabled** in this packaging. The API is public, read-only and
contains no secrets or write operations, and discoverability serves the
research/journalist audience. If the deployment later becomes private or
rate-limited, disabling docs is a one-line change in `src/api.py`
(`docs_url=None, redoc_url=None, openapi_url=None`) and should be decided
together with the access model, not silently.

## Updating the data snapshot from `data/daily`

The image built from `master` serves the tracked baseline snapshot. To
publish the accumulated daily state instead:

```bash
git fetch origin data/daily
git worktree add /tmp/data-daily origin/data/daily   # contains state/
python scripts/data_state.py verify --state-dir /tmp/data-daily
python scripts/data_state.py restore --state-dir /tmp/data-daily --work-dir .
docker build -t syrian-airport-data-engine:$(date +%F) .
```

`restore` verifies manifest SHA-256 hashes and SQLite integrity before
overwriting the work-tree copies, and refuses corrupt state. It only
touches the local work tree copies of `data/damascus_airport.db`,
`data/processed/` and rolling raw JSON — never commit those back to
`master` (the protected baseline must stay byte-identical); build the
image, then `git checkout -- data/` to restore the baseline locally.
Tag images by snapshot date (and ideally the `data/daily` commit) so a
rollback is just redeploying the previous tag.

Reports (`reports/*.csv|json`) are not part of the daily state; they
change only when audit/coverage scripts are re-run and committed.

## Production shape (options, owner decides)

- **Small VPS + Compose + reverse proxy** (e.g. Caddy for automatic TLS):
  full control, you own OS patching. Put the proxy in front, keep the
  container port unexposed publicly, set `ALLOWED_ORIGINS` to the domain.
- **Managed container platform**: push the image or connect the repo;
  TLS and restarts handled. The immutable-snapshot model needs no volume.
  Check sleep/idle limits and region/payment constraints before choosing.
- Either way: monitor two different failures separately — uptime
  (`/health`) and data freshness (`/api/ingestion/health`,
  `overall_status` / `data_as_of`). A green server with stale data is
  still an incident for this project.

## Verification status

This packaging was authored in an environment **without Docker**, so the
image build itself was not executed there. What was verified: the exact
Uvicorn command the container runs was started locally and `/health`, `/`
and `/api/geo/routes` were checked; static packaging tests
(`tests/test_docker_packaging.py`) pin the Dockerfile/.dockerignore/
Compose invariants. First real `docker build` should confirm image size
and the healthcheck turning healthy, ideally as a CI smoke step.
