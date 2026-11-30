# Project progress

## Phase status

| Phase                                       | Status             | Notes                                                                                                                                                                                                  |
| ------------------------------------------- | ------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| 0. FastAPI foundation                       | Done               | `/health`, root identity endpoint, Pydantic settings, and localhost CORS.                                                                                                                              |
| 1. PostgreSQL and sample data               | Implemented        | PostgreSQL 16 schema, isolated reader/history roles, indexes, seed job, 12 months of data and an intentional campaign change/ROAS drop. Running database integration uses the read-only role.          |
| 2. Dashboard                                | Done               | Responsive dashboard, KPIs, revenue/product charts, campaign table, range selector, sample label, and chat UI.                                                                                         |
| 3. Chat API                                 | Done               | Typed response includes validated plan, interpretation, clarification state, and suggestions; synchronous endpoint and SSE stream preserved.                                                           |
| 4. Text-to-SQL                              | Done               | Shared mock/real query-plan contract, metric registry, SQLGlot plan-consistency check, SELECT-only policy, auto-limit, read-only role, and timeout.                                                    |
| 5. LangGraph and streaming                  | Done               | Understand, generate, validate, execute, mismatch/execution retry (two retries maximum), clarify-without-query, and grounded summary nodes.                                                            |
| 6. Explain why, charts, MCP, history        | Done               | Explain comparisons use resolved current/previous windows; plan-derived charts and conversation metadata; MCP access checks preserved.                                                                 |
| 7. Evals and tracing                        | Done               | 77 questions, including 21 direction/metric/limit/window cases with independent PostgreSQL ranking oracles; optional Langfuse.                                                                         |
| 8. Packaging and docs                       | Done               | Existing Dockerfiles and Compose stack preserved; docs cover query-plan extension and metric/dimension additions.                                                                                      |
| Final build 1. Provider abstraction         | Done               | Shared mock/OpenAI structured provider contract; cached OpenAI client, configurable limits, safe errors, and explicit visible fallback.                                                                |
| Final build 2. Typed analytics tools        | Done               | Typed bounded registry shares SQLGlot validation and parameterized read-only execution; common plans route to one bounded operation.                                                                   |
| Final build 3. MCP client/server            | Done               | Extended the existing FastMCP server; in-process memory-transport client adds typed tools/resources/prompts without a public port.                                                                     |
| Final build 4. Prompt defenses              | Done               | User text and database rows are explicitly untrusted; no model tool dispatch; answer filtering blocks prompt/credential echoes and unsafe row labels.                                                  |
| Final build 5. DB authorization/audit       | Done               | SQLGlot table/column/function allowlists, read-only validator, existing DB timeout/role caps, and fingerprint-only structured audit; no schema migration needed. RLS deferred for single-tenant model. |
| Final build 6. Evaluation and observability | Done               | Request IDs, latency/token/cost fields, mock-default eval expansion, and tracing metadata are implemented. The latest mock eval passes 81/81 cases (100%) and meets the 95% threshold.                 |
| Final build 7. Production readiness         | Done for safe prep | Added exact-origin CORS configuration, per-process chat rate limiting, API/frontend security headers, and a deployment-readiness checklist. No deployment was performed.                               |

## Run

From the root in PowerShell:

```powershell
Copy-Item .env.example .env
docker compose up --build
```

Keep `USE_MOCK_LLM=true` for a no-key run. Start Docker Desktop's Linux engine first. See [README.md](./README.md) for local development, tests, evals, and deployment notes.

## Validation completed

- Backend: `uv run rtk pytest -q --ignore=tests/test_postgres_integration.py` passes, 344 tests; PostgreSQL integration checks passed (3 ranking/role tests plus the token-column migration check); `uv run python -m compileall -q app tests` passes.
- Frontend production build and ESLint pass. Vite reports a roughly 682 kB uncompressed JS chunk (about 199 kB gzip).
- SQL tests cover read-only policy, plan consistency, and bounded serialized results; unsupported inputs execute no SQL; cache keys include plan fields.
- The live database role-hardening and conversation-capability migration were applied. Role privilege/timeout tests passed, passwords for the admin, analytics-reader, and history roles were rotated, and all three host TCP URLs were verified without printing credentials.
- Provider phase verified: 355 backend tests passed; backend compile, frontend lint/build, and Compose config passed. Provider failures never fall back unless configured; fallback is surfaced in the response.
- Typed-tool and MCP phases verified: 365 backend tests passed before MCP resource discovery; MCP-specific discovery/call tests passed separately; backend compile, frontend lint/build, and Compose config passed. The agent uses the local in-memory MCP transport; no service port was added.
- Redis now requires authentication; its authenticated ping and cache-down fallback tests passed. PostgreSQL, Redis, API, and frontend are healthy and published only on loopback. PostgreSQL uses host port `15432` to avoid a host PostgreSQL service occupying `5432`.
- The seed job was run against existing data and safely skipped without truncating retail data or conversation history. The `postgres_data` volume was retained.
- Conversation history now requires a random per-conversation bearer capability; only its hash is stored. The schema migration adds the token-hash column without deleting existing messages.
- Dashboard KPI endpoint returned HTTP 200 after credential rotation. Docker Compose configuration parses.
- Final build verification: 383 backend tests passed; backend compile, frontend lint/build, and `docker compose config --quiet` passed. The frontend build retains the existing ~683 kB chunk warning.
- The mock evaluation runner generated `backend/eval-results/report.json` and `report.md`: 81/81 passed (100%); the configured 95% regression threshold passed. Focused eval/planner/tool tests passed (240 tests).
- Mock eval fixes were not applied to Docker images: images were not rebuilt, per the development-only task restriction.
- CORS origin JSON parsing and the chat/stream rate limiter are covered by focused tests. Rate limiting is in-process only and must be enforced at a shared gateway for multiple replicas.
- A browser screenshot check and live deployment validation were not performed. No containers were rebuilt; the real `.env`, database roles, credentials, migrations, and volumes were not changed during the final build.

## Known issues / manual actions

- Backend/frontend images were rebuilt with the approved changes and restarted; the live history API now denies requests without a valid conversation token.
- The project still uses synthetic sample data. The UI labels it as an example; set `DATA_MODE=live` only when replacing it with real data.
- Use unique URL-safe values for database and Redis secrets in `.env`; the active local `.env` has been updated and must not be committed.
- Pre-migration conversation rows have no capability-token hash and are intentionally unavailable through the history API; they remain stored in PostgreSQL.
- Conversation tokens provide capability access, not a centralized user identity. Add OIDC and owner mapping before a multi-user deployment.
- Set `USE_MOCK_LLM=false` and provide an OpenAI API key only if real model calls are desired.
- `SEED_MODE=reset` is restricted to `SEED_TARGET_DB` and requires `ALLOW_DEMO_RESET=true`; it resets demo retail tables but preserves conversations.
- `CORS_ORIGINS` is a JSON list of exact origins; configure production HTTPS origins explicitly. The local rate limiter is process-local and is not sufficient as the only limiter in a replicated deployment.
- See [DEPLOYMENT-READINESS.md](./DEPLOYMENT-READINESS.md) for the OIDC, secret-management, network/TLS, monitoring, backup, and pre-launch work that remains.
