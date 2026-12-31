# April — Multi-Product Analytics

April is a B2B SaaS product analytics platform in active development. It collects business
events from customer applications, layers reviewed semantic definitions on top of a generic
event model, and exposes deterministic reporting through dashboards and a read-only MCP
interface.

## Demo

[Watch the April Analytics demo](https://github.com/rajath-u-shetty56/April/releases/download/demo-v1/april-demo.mp4)

The current implementation includes:

- Django and PostgreSQL application setup;
- workspace and project data boundaries;
- project-scoped ingestion credentials;
- single-event and bulk ingestion endpoints;
- immutable event storage and UUID-based deduplication;
- flexible event properties;
- event, event-property, group-profile, and group-property catalogs;
- generic event, adoption, funnel, transition, and comparison queries;
- a local read-only MCP server;
- reusable semantic report and dashboard definitions;
- a staff-only semantic dashboard demo; and
- one deterministic dataset that can be loaded into both April and PostHog.

The staff dashboard demo validates reporting; a production customer-facing UI and hosted MCP
transport are not implemented yet. The same semantic reporting services power the dashboard API,
staff demo, and local MCP.

## Repository structure

```text
src/analytics_platform/
├── catalog/         # Workspaces and projects
├── event_catalog/   # Event and event-property catalog entries
├── events/          # Immutable event occurrences
├── group_analytics/ # Current group profiles and group-property catalog entries
├── ingestion/       # Credentials, validation, capture, bulk and deduplication
├── analytics/       # Generic read-only analytics queries
├── semantics/       # Semantic definitions and report/dashboard execution
├── mcp_adapter/     # Typed MCP tools
└── common/          # Shared model and property-catalog behavior
```

For design and agent routing, start with [AGENTS.md](AGENTS.md) and the full documentation index in [docs/README.md](docs/README.md). Core references:

- [Architecture](docs/architecture.md)
- [Data model](docs/data-model.md)
- [Event contract](docs/event-contract.md)
- [Semantic reporting](docs/semantic-reporting.md)
- [Metric reference](docs/metric-reference.md)
- [Ingestion credential decision](docs/ingestion-credentials-decision.md)

## Prerequisites

Install the following before starting:

- Git
- Docker with Docker Compose
- [uv](https://docs.astral.sh/uv/)
- `curl`
- Python 3.12–3.14; `uv` will create and manage the project environment

PostHog is optional and is only needed for the parity comparison.

## 1. Start April locally

Clone the repository and install the Python dependencies:

```bash
git clone <repository-url>
cd april
cp .env.example .env
uv sync
```

Start PostgreSQL, wait for it to become healthy, and apply the migrations:

```bash
docker compose up -d --wait postgres
uv run python manage.py migrate
uv run python manage.py check
```

Start Django:

```bash
uv run python manage.py runserver
```

Verify the application from another terminal:

```bash
curl http://localhost:8000/health/
```

Expected response:

```json
{"status": "ok"}
```

## 2. Create a workspace, project, and ingestion credential

The management APIs require a Django staff user. Create one and generate its local API token:

```bash
uv run python manage.py createsuperuser
uv run python manage.py drf_create_token <username>
export APRIL_ADMIN_TOKEN='<token returned by drf_create_token>'
```

Create a workspace:

```bash
curl --fail-with-body --request POST http://localhost:8000/api/v1/workspaces/ \
  --header "Authorization: Token ${APRIL_ADMIN_TOKEN}" \
  --header "Content-Type: application/json" \
  --data '{"key":"happyfox","name":"HappyFox"}'
```

Copy the returned workspace `id`, then create a project:

```bash
export APRIL_WORKSPACE_ID='<workspace UUID>'

curl --fail-with-body --request POST \
  "http://localhost:8000/api/v1/workspaces/${APRIL_WORKSPACE_ID}/projects/" \
  --header "Authorization: Token ${APRIL_ADMIN_TOKEN}" \
  --header "Content-Type: application/json" \
  --data '{"key":"main","name":"Main analytics"}'
```

Copy the returned project `id` and create a named ingestion credential:

```bash
export ANALYTICS_PROJECT_ID='<project UUID>'

curl --fail-with-body --request POST \
  "http://localhost:8000/api/v1/projects/${ANALYTICS_PROJECT_ID}/ingestion-credentials/" \
  --header "Authorization: Token ${APRIL_ADMIN_TOKEN}" \
  --header "Content-Type: application/json" \
  --data '{"name":"mock-dataset-loader"}'
```

The response contains a `secret`. Save it when it is returned because April stores only its hash and
cannot display the secret again. Ingestion credentials can later be rotated or revoked through the
same staff API.

```bash
export ANALYTICS_INGESTION_KEY='<secret returned above>'
export ANALYTICS_BASE_URL='http://localhost:8000'
```

Do not commit either the staff token or ingestion credential.

## 3. Load and verify the mock dataset

Inspect the deterministic dataset without sending anything:

```bash
uv run python scripts/mock_analytics_dataset.py --describe
```

Load it into the project created above:

```bash
uv run python scripts/mock_analytics_dataset.py
```

Expected counts:

```text
36 group-profile events
11123 behavioral events
11159 total events
32 account group profiles
24 event definitions
```

The successful ingestion response should report `11159` created events and no rejected events. The
dataset uses deterministic UUIDs, so running the command again should report all events as
duplicates rather than inserting another copy.

Run the deterministic analytics validation:

```bash
uv run python scripts/mock_analytics_analysis.py
```

A successful result contains:

```json
"assertion_failures": []
```

The dataset covers Helpdesk, Contact Center, BI, and Rise between July 5 and September 19, 2026.
Its historical entitlement results depend on the included, correctly timestamped `$groupidentify`
history.

## 4. Connect the local MCP

The MCP is read-only and fixed to one project at startup. It reads PostgreSQL directly, so
PostgreSQL must remain running. Django's `runserver` process is not required after the dataset has
been loaded.

Find the absolute paths required by desktop MCP clients:

```bash
command -v uv
pwd
```

For Cursor, add a server to the project-level `.cursor/mcp.json` or the user-level
`~/.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "april": {
      "command": "/absolute/path/to/uv",
      "args": [
        "--directory",
        "/absolute/path/to/april",
        "run",
        "python",
        "scripts/run_analytics_mcp.py"
      ],
      "env": {
        "ANALYTICS_PROJECT_ID": "<project UUID>"
      }
    }
  }
}
```

Use absolute paths because desktop applications may not inherit the shell's `PATH`. Reload the MCP
server or restart the client after changing its configuration.

A useful first verification prompt is:

> Use `discover_analytics_catalog` and summarize the available products, events, event properties,
> and group properties. Do not infer information that is not returned by the tool.

After seeding semantic reporting, try:

> Discover the Contact Center semantic dashboards, run the PM overview from July 5 through
> September 15, 2026, and explain the returned metrics without recalculating them.

The MCP exposes these generic tools:

- `discover_analytics_catalog`
- `discover_semantic_reporting`
- `run_semantic_dashboard`
- `run_semantic_report`
- `get_account_health`
- `query_events`
- `analyze_group_state`
- `query_group_activity`
- `analyze_group_adoption`
- `analyze_group_funnel`
- `analyze_group_transitions`
- `compare_group_activity`

Tool date ranges require timezone-aware timestamps and use an inclusive start and exclusive end.
The MCP accepts structured analytics arguments only; it does not expose arbitrary SQL, raw user-ID
exports, write operations, or a runtime project selector.

## 5. Load the same dataset into PostHog

Create a dedicated empty PostHog project. Use its public project capture token—not a personal API
key—and select the ingestion host for its region.

First inspect and validate the translated payload locally:

```bash
uv run python scripts/posthog_mock_analytics_dataset.py --describe
uv run python scripts/posthog_mock_analytics_dataset.py --dry-run
```

The expected source fingerprint is:

```text
e58716ba6e38e497d5b04d8de06e5a2c473d31bb6f7bdbb2a1422b3ea82f50ed
```

Send the dataset once:

```bash
export POSTHOG_PROJECT_TOKEN='<PostHog project capture token>'
export POSTHOG_HOST='https://us.i.posthog.com' # Use the EU origin for an EU project
export POSTHOG_TIMEOUT_SECONDS=30

uv run python scripts/posthog_mock_analytics_dataset.py --send
unset POSTHOG_PROJECT_TOKEN
```

PostHog acknowledges ingestion before every event is necessarily available to queries. Allow a few
minutes for its event and property catalogs to update.

When building an insight, select a custom date range covering July 5 through September 14, 2026.
PostHog's default recent-date range will not include this fixed dataset.

April's `groups.account` association is translated to PostHog's `$groups.account`. It is not copied
into a normal event property named `account`. PostHog's group-level UI requires Group Analytics. For
this mock dataset only, `synthetic_scenario = acme` selects the same Acme event population when Group
Analytics is unavailable.

Use a dedicated PostHog project and avoid repeated sends. The translated events reuse deterministic
UUIDs, but PostHog deduplication and query availability can be eventual.

## 6. Run the project checks

PostgreSQL must be running because the test suite creates a PostgreSQL test database.

```bash
uv run ruff check .
uv run python manage.py check
uv run python manage.py makemigrations --check --dry-run
uv run pytest
```

The suite runs against PostgreSQL and covers ingestion, analytics, MCP, semantics, and reporting.

Cross-layer stress tests live in `tests/validation/` and run with the rest of the suite. See
[docs/research/stress-test-program.md](docs/research/stress-test-program.md). CI runs the same
`uv run pytest` through `.github/workflows/validation.yml`. Tests need PostgreSQL running but no
`.env` file; they use their own test database. Of the values in `.env`, tests read only `DATABASE_URL`.
The dashboard page script has its own tests: `node --test tests/ui/*.test.mjs`.

For an optional black-box check against a running Django server, set the same
`ANALYTICS_BASE_URL` and `ANALYTICS_INGESTION_KEY` used by the mock loader, then run:

```bash
uv run python scripts/black_box_ingestion_edge_cases.py
```

This script uses only the public HTTP endpoints. It exercises successful ingestion,
retries, UUID conflicts, validation failures, group updates, bulk behavior,
authentication, request limits, and concurrent identical requests. It creates test
events in the selected project, so use a disposable local project when a clean demo
dataset matters.

## API summary

Staff management endpoints:

- `GET/POST /api/v1/workspaces/`
- `GET/POST /api/v1/workspaces/{workspace_id}/projects/`
- `GET/POST /api/v1/projects/{project_id}/event-definitions/`
- `GET/PATCH /api/v1/projects/{project_id}/event-definitions/{definition_id}/`
- `GET/POST /api/v1/projects/{project_id}/ingestion-credentials/`
- `POST /api/v1/projects/{project_id}/ingestion-credentials/{credential_id}/rotate/`
- `POST /api/v1/projects/{project_id}/ingestion-credentials/{credential_id}/revoke/`
- `GET /api/v1/projects/{project_id}/dashboards/{dashboard_key}/results/` — execute a published
  semantic dashboard for the supplied product and time period.

Producer endpoints use `Authorization: Bearer <ingestion credential>`:

- `POST /api/v1/capture/` — ingest one event;
- `POST /api/v1/bulk/` — ingest multiple independently committed events.

See the [event contract](docs/event-contract.md) for request examples, validation limits, retries,
deduplication, and error codes.

### Contact Center semantic dashboard

Create or update the Contact Center semantic and reporting definitions for an existing project:

```bash
uv run python manage.py seed_contact_center_semantics --project-id '<project UUID>'
uv run python manage.py seed_contact_center_reporting --project-id '<project UUID>'
```

To compose a generic PM dashboard from already published behavior, audience, and feature keys,
see `configure_pm_dashboard` in
[customer onboarding](docs/customer-onboarding-and-semantic-configuration.md).

After signing in to Django admin as a staff user, open:

```text
http://localhost:8000/demo/projects/<project UUID>/products/contact_center/dashboards/pm_overview/?start=2026-07-05T00:00:00Z&end=2026-09-15T00:00:00Z
```

Choose a period covered by the project's events. The page calls the read-only dashboard result
endpoint and renders product-health KPIs, trends, activation funnels, account and user
retention, engagement segments, feature adoption, slipping-away accounts, seat utilization,
and accounts with notable usage changes. Account rows link to a detailed health view that
explains usage change, active seats, feature adoption, and observed risk signals.
See [semantic reporting](docs/semantic-reporting.md) for the response contract and current scope.

## Existing-data property backfill

Fresh projects do not need this command. After applying the current migrations to a database that
already contains events, populate the event and group property catalogs with:

```bash
uv run python manage.py backfill_property_catalog \
  --project-id '<project UUID>' \
  --batch-size 500
```

The command is bounded and idempotent. Use `--after-event-pk` and the original
`--through-event-pk` high-water value to resume an interrupted run.

## Resetting the local environment

Stop the containers while retaining PostgreSQL data:

```bash
docker compose down
```

To deliberately delete the local PostgreSQL volume and start from an empty database:

```bash
docker compose down -v
```

The second command permanently deletes the local April database. Run migrations and recreate the
workspace, project, and credentials afterward.

## Current limitations

- Ingestion writes synchronously to PostgreSQL; there is no Kafka or background ingestion queue.
- ClickHouse is not used yet.
- The MCP supports local stdio only and has no remote transport or end-user authentication.
- There is no production SDK yet.
- The semantic dashboard is an internal staff demo, not a production customer-facing frontend.
- Cross-product user overlap compares exact `distinct_id` values; April does not resolve different
  product-specific IDs to the same person.
- Product classification is carried in event properties rather than a separate Product model.
- Workspaces and projects are logical boundaries in one database. Separate databases or deployments
  for testing, staging, and production are deployment choices, not behavior enforced by these
  models.
