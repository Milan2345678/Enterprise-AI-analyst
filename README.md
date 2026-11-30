# Enterprise AI Retail Analyst

A retail analytics workspace with a read-only PostgreSQL data layer and a mock-first AI analyst. Ask about sales, products, or campaigns; follow the SQL safety and query steps as they run; review the answer, result rows, and a chart.

## What is included

- React, TypeScript, Recharts and a responsive dark-friendly dashboard.
- FastAPI endpoints for KPIs, daily revenue, top products, campaigns, chat, and conversation history.
- PostgreSQL 16 schema and deterministic Faker seed data covering 12 months. A recent campaign week includes a logged keyword/bid change and a deliberate ROAS decline for explain-why analysis.
- A LangGraph workflow with a validated query plan for metric, entity, direction, limit, and resolved dates; plan-consistent SQL checks; read-only execution; bounded retries; and grounded answers.
- `LLM_PROVIDER=mock` by default. Mock mode needs no OpenAI key and makes no model calls. OpenAI is opt-in; its client is process-cached, has bounded retries and a timeout, and validates every structured response. Provider failures never silently switch modes; set `LLM_FALLBACK_TO_MOCK=true` to opt into a visibly flagged mock response.
- SQLGlot parsing, one SELECT statement only, comment/write rejection, automatic row limits, a PostgreSQL statement timeout, and a dedicated SELECT-only database role.
- A schema-derived relation/column allowlist and safe-function allowlist protect generated and MCP queries. Audit events record request/conversation IDs, tool name, SQL fingerprint, validation outcome, row count, and latency without SQL text, tokens, or results.
- A typed allowlist of parameterized analytics operations (sales, product/category performance, campaign comparison/performance, and ROAS trends), shared by the graph and an extended FastMCP server. MCP uses a private in-process memory transport in the agent, exposes schema/prompt discovery, and opens no network port. Every database tool checks for `analyst_reader`.
- An 81-question eval dataset and a runner that checks direction, limits, independent PostgreSQL ranking results, groundedness, refusal, injection resistance, and regression thresholds.
- Optional Redis response caching and Langfuse model-call traces. Neither is required for mock mode.
- Database and Redis ports are published only on `127.0.0.1`; Redis requires a password. The seed job defaults to non-destructive `if_empty` mode and never truncates conversation history.

## Start the full stack (PowerShell)

Docker Desktop with the Linux container engine must be running. From the project root:

```powershell
Copy-Item .env.example .env
docker compose up --build
```

The `.env.example` contains local-only placeholder database and Redis passwords. Replace them in `.env` with unique URL-safe values before running the stack. The database is bound to loopback port `15432` to avoid conflicts with a host PostgreSQL service on `5432`. Leave `USE_MOCK_LLM=true` to run without an API key.

Database roles and Redis use password authentication. For an existing volume, changing a password in `.env` alone does not change PostgreSQL; issue a role password migration through an authenticated admin connection, then update the corresponding `DATABASE_URL`, `DATABASE_ADMIN_URL`, or `HISTORY_DATABASE_URL`. The checked-in role-hardening migration sets reader/history timeouts and revokes temporary-table and public-schema create access without deleting data.

For an existing volume, apply the idempotent migration before using the protected history API:

```powershell
Get-Content -Raw 'backend\app\db\migrations\001_harden_roles.sql' | docker compose exec -T db sh -c 'psql -X -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1'
```

Conversation history uses a random per-conversation bearer capability: the server returns it with the first chat response, stores only its SHA-256 hash, and requires it in the `Authorization: Bearer` header to continue the chat or read its history. The browser keeps it in component state and does not render or persist it. Existing conversations created before this migration have no token hash; their rows are preserved but cannot be fetched through the API. This is capability-based access, not an organization-wide identity provider; use OIDC and user ownership for multi-user deployments.

Open:

- Dashboard: <http://localhost:5173>
- API health: <http://localhost:8000/health>
- OpenAPI docs: <http://localhost:8000/docs>

The first database initialization creates the restricted roles and tables. The `seed` service creates sample data only when retail tables are empty; existing data is left untouched. `SEED_MODE=off` skips seeding. To replace only the demo retail dataset, set `SEED_MODE=reset` and explicitly opt in with `ALLOW_DEMO_RESET=true`; this mode is restricted to `SEED_TARGET_DB` and never truncates conversation history. Follow startup with:

```powershell
docker compose ps
docker compose logs backend
```

Use `docker compose down` to stop services while retaining database volumes.

## Run services locally

Start PostgreSQL and Redis through Compose, then run the backend and frontend in separate PowerShell terminals:

```powershell
docker compose up -d db redis seed
```

```powershell
Set-Location backend
uv sync
uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

```powershell
Set-Location frontend
npm ci
npm run dev
```

The backend reads the root `.env` file. Dashboard queries use the `analyst_reader` role; the separate `analyst_history` role can write only to conversation tables.

## Environment

| Variable | Purpose | Default |
| --- | --- | --- |
| `LLM_PROVIDER` | Provider selection (`mock` or `openai`); explicit value takes precedence | `mock` |
| `USE_MOCK_LLM` | Legacy provider toggle when `LLM_PROVIDER` is unset | `true` |
| `OPENAI_API_KEY` | Required only for `LLM_PROVIDER=openai` | empty |
| `LLM_MODEL` | OpenAI model name | `gpt-4o-mini` |
| `LLM_TEMPERATURE` | OpenAI response temperature | `0` |
| `LLM_MAX_TOKENS` | Per-call output-token ceiling | `1200` |
| `LLM_TIMEOUT_SECONDS` | Provider request timeout | `30` |
| `LLM_MAX_RETRIES` | Bounded retries for transient or malformed responses | `2` |
| `LLM_FALLBACK_TO_MOCK` | Explicitly allow a visibly flagged mock answer after provider failure | `false` |
| `DATABASE_URL` | Read-only analytics connection | local PostgreSQL role on port `15432` |
| `DATABASE_ADMIN_URL` | Seed-only database connection | local PostgreSQL admin role |
| `HISTORY_DATABASE_URL` | Conversation-only database role | local PostgreSQL role |
| `ANALYST_DB_PASSWORD` | Password for the read-only analyst role | local placeholder |
| `ANALYST_HISTORY_PASSWORD` | Password for the conversation role | local placeholder |
| `REDIS_PASSWORD` | Redis authentication secret; use URL-safe characters | required by Compose |
| `REDIS_URL` | Optional dashboard cache; authenticated in local development | unset outside Compose |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | Optional model tracing | unset |
| `DATA_MODE` | Label dataset as `sample` or `live` | `sample` |
| `CORS_ORIGINS` | JSON list of exact browser origins allowed by the API | `["http://localhost:5173"]` |
| `REQUEST_RATE_LIMIT_PER_MINUTE` | Per-process chat and chat-stream limit per client address | `30` |
| `STATEMENT_TIMEOUT_MS` | PostgreSQL query timeout | `5000` |
| `QUERY_MAX_ROWS` | Maximum generated-query rows | `500` |
| `QUERY_MAX_RESULT_BYTES` | Maximum serialized query-result size | `1000000` |
| `QUERY_MAX_CELL_LENGTH` | Maximum characters in a returned string cell | `4096` |
| `SEED_MODE` | `if_empty`, `off`, or guarded `reset` for demo data | `if_empty` |
| `ALLOW_DEMO_RESET` | Explicit consent required for reset mode | `false` |
| `SEED_TARGET_DB` | Only database where seeding/reset is permitted | `retail_analytics` |

Never put production credentials in source control. `.env` is ignored by git.

To opt into real OpenAI calls, set `LLM_PROVIDER=openai` and provide `OPENAI_API_KEY` in your private `.env`; configure the model and per-call budget keys above as needed. The legacy `USE_MOCK_LLM=false` works when `LLM_PROVIDER` is unset. Do not enable fallback unless returning a clearly disclosed deterministic mock answer on provider errors is acceptable.

## Tests and evaluation

```powershell
Set-Location backend
uv run pytest -q
uv run python -m app.evals.runner
```

The evaluation runner defaults to mock mode, requires the seeded PostgreSQL database, and writes `backend/eval-results/report.json` and `backend/eval-results/report.md`. It reports correctness, independent database oracles, groundedness, refusal, injection resistance, latency, token usage, estimated cost, and regression thresholds. Use `uv run python -m app.evals.runner --real` only to explicitly opt into OpenAI-backed evals.

Each chat request receives an `X-Request-ID` propagated through graph state and safe Langfuse task metadata. Structured logs report latency, token usage and an estimated cost using `LLM_ESTIMATED_COST_PER_1K_TOKENS`; audit logs include only conversation IDs, tool/SQL fingerprints, validation outcomes and row counts. No query text, prompts, result rows, or bearer tokens are logged or sent to Langfuse.

## Query plans and extending analytics

The chat graph first converts a question into a Pydantic-validated plan. Mock mode uses the deterministic parser; real mode requests the same structured plan from the configured model. SQL is then compiled from the plan in mock mode or generated against that plan in real mode, and SQLGlot checks its metric ordering, direction, limit, date bounds, completed-order filter, source tables, and stable tie-breaker before execution. Questions the plan cannot support are clarified without running SQL. The response includes the plan interpretation and assumptions.

To add a metric, extend the `QueryPlan` metric literal and `METRIC_REGISTRY` in `backend/app/schemas/chat.py` and `backend/app/services/query_plan.py`. Define its expression, source tables/joins, date column, filters, label, and formatting there; then update the mock parser synonyms, the independent database oracle in `backend/app/evals/runner.py`, and focused plan/consistency/chart tests. ROAS must remain a ratio of summed sales to summed spend, not an average of row-level ROAS.

To add a dimension, add its typed plan value and natural-language terms, then implement the supported fact-table grouping and deterministic tiebreaker in the plan SQL compiler and independent eval oracle. Extend plan-vs-SQL checks and add cases that validate both directions against database-computed results. Keep dimensions that cannot be joined to a requested metric as clarification cases rather than guessing.

The analyst routes common validated plans through the MCP server using an in-process memory transport; open-ended plans use the existing SQL generation and SQLGlot validation path. This adds no exposed network service. To run the same MCP server over stdio from the backend directory:

```powershell
uv run python -m app.mcp_server.server
```

## Architecture

```mermaid
flowchart LR
    Browser["React dashboard"] -->|REST and SSE| API["FastAPI"]
    API --> Graph["LangGraph analyst"]
    Graph --> Plan["Validated query plan"]
    Plan --> Prompt["Metric registry SQL or OpenAI structured JSON"]
    Graph --> LocalMCP["MCP client (in-process memory transport)"]
    LocalMCP --> Tools["Typed analytics tool registry"]
    Tools --> Guard["SQLGlot SELECT policy"]
    Guard --> Reader["PostgreSQL analyst_reader"]
    API --> History["PostgreSQL analyst_history"]
    API -. optional .-> Redis["Redis cache"]
    Graph -. optional .-> Langfuse["Langfuse traces"]
    MCP["MCP stdio server"] --> Tools
    Seed["Faker seed job"] -->|admin connection| DB["PostgreSQL 16"]
    Reader --> DB
    History --> DB
```

The analyst query connection is read-only at both the SQL policy and database-role layers. Conversation history uses an isolated role with permissions limited to the two conversation tables. OpenAI calls are opt-in; the mock graph still uses the SQL validator, query executor, database, and Pydantic response contracts.

The current deployment is single-tenant: SQL authorization uses a shared analytics role, and conversation capability tokens are not a tenant identity. Row-level security is intentionally not enabled until authenticated user ownership and tenant scoping exist. The SQL policy independently restricts schema relations, columns, statement types, functions, joins, nesting, row count, and result size; PostgreSQL enforces read-only transactions and statement timeouts server-side.

See [DEPLOYMENT-READINESS.md](./DEPLOYMENT-READINESS.md) for the pre-launch security, identity, network, operations, and backup checklist. The built-in chat limiter is process-local; use shared gateway enforcement when running multiple API replicas.

## AWS deployment notes

Use ECS or EKS for the API and frontend behind an Application Load Balancer; use private subnets for PostgreSQL and Redis. Prefer RDS PostgreSQL with automated backups, encryption, Multi-AZ where required, and separate runtime/seed database credentials. Store OpenAI and database secrets in AWS Secrets Manager, inject them at task startup, and rotate them. Use ElastiCache only when cache availability is configured; the API can run without Redis. Terminate TLS at the load balancer, restrict database security groups to application tasks, add health-based deployment checks, and publish structured logs/metrics to CloudWatch. Do not expose the database or MCP stdio process to the public internet.

## Screenshots

Add a dashboard capture here after starting the seeded stack. The committed sample data is synthetic and clearly labeled in the UI.
