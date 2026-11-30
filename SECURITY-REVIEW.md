# Enterprise AI Analyst Security Review

**Review date:** 2026-11-28  
**Mode:** Read-only audit; secrets redacted  
**Evidence labels:** Verified live, verified in code, inferred. Confidence is shown per finding.

## Summary findings

| # | Severity | File | Lines | Vulnerability | Confidence |
|---|----------|------|-------|---------------|------------|
| 1 | 🟠 HIGH | `backend/app/routers/chat.py` | 46-51 | [VERIFIED IN CODE] Conversation-history lookup has no authentication or ownership check; a conversation ID can expose stored content. | 9/10 |
| 2 | 🟠 HIGH | `docker-compose.yml` | 10-11, 26-27 | [VERIFIED LIVE] PostgreSQL and Redis are published on all host interfaces. PostgreSQL SSL is off and loopback `pg_hba.conf` entries use `trust`. | 9/10 |
| 3 | 🟡 MEDIUM | `docker-compose.yml` | 59 | [VERIFIED LIVE / VERIFIED IN CODE] Redis requires a password, but the backend `REDIS_URL` has no credential. Cache connections may fail or use fallback behavior. | 8/10 |
| 4 | 🟡 MEDIUM | `.env.example` | 7-12 | [VERIFIED IN CODE] Predictable placeholder database credentials are usable defaults if copied unchanged. | 9/10 |
| 5 | 🟡 MEDIUM | `docker-compose.yml` | 66-67, 93-94 | [VERIFIED LIVE / VERIFIED IN CODE] Backend and frontend ports are published on all host interfaces without application authentication or TLS termination in this stack. | 8/10 |

No Critical finding was identified in the returned audit evidence. Do not treat this summary as a full production-readiness certification.

## Configuration and live observations

| Service / setting | Audit observation |
|---|---|
| PostgreSQL | Compose publishes port 5432 on all host interfaces. Live server reports `listen_addresses=*`, `ssl=off`, and `password_encryption=scram-sha-256`. |
| PostgreSQL authentication | Live `pg_hba.conf` uses `trust` for local sockets and loopback addresses; remaining IPv4/IPv6 rules use SCRAM. |
| PostgreSQL roles | `analyst_reader` and `analyst_history` were reported live as non-superuser and non-bypass-RLS roles. Reader has SELECT-only grants on analytics tables. History has SELECT/INSERT/UPDATE grants on conversation tables. |
| PostgreSQL reader session | Backend's live principal was reported as `analyst_reader`; `default_transaction_read_only=on`. |
| Redis | Live `requirepass` is enabled. Compose's backend URL is `redis://redis:6379/0`, without a password. Redis port 6379 is published on all host interfaces. |
| Backend | Live service was reported healthy, with `USE_MOCK_LLM=true`, sample data mode, and no configured OpenAI key. Port 8000 is published on all host interfaces. |
| Frontend | Port 5173 is published on all host interfaces. No database credential exposure was reported in the frontend evidence. |
| CORS | Code/live setting was reported restricted to `http://localhost:5173`; CORS is not authentication. |
| Local secrets | `.env` exists and `.gitignore:1` excludes it. Secret values are intentionally omitted from this report. |
| Repository history | The workspace root is not a Git repository, so tracked-secret and commit-history checks could not be completed. |

Several requested checks were not established by the available audit evidence and remain **not verified**: the exact full environment-variable-to-service mapping; whether changing `POSTGRES_PASSWORD` updates an already-initialized database role; all role attributes and role-level timeouts; table/schema/default privileges and `PUBLIC CREATE`; validator bypass cases and validator reuse by chat/evals/MCP; complete auth, request limits, rate limits and response leakage; prompt-injection/data-trust paths; MCP transport and access-check implementation; container user/image pinning, build-secret handling and `.dockerignore`; seed execution safeguards; LLM token/cost/time budgets; logging/Langfuse redaction; frontend `dist`/`VITE_*` secret scan; dependency versions/audit; and startup rejection of placeholder secrets. These need evidence before deployment.

## Safe password migration without deleting volumes

Do not delete or recreate the PostgreSQL data volume. For an initialized database, changing the Compose `POSTGRES_PASSWORD` value alone should not be treated as rotating the existing database role password; update the live role explicitly, then synchronize application configuration.

1. Generate separate strong secrets for the administrator, `analyst_reader`, `analyst_history`, and Redis.
2. Store them in a protected secret store or restricted local environment file; do not print them in logs or commit them.
3. While PostgreSQL remains running, use an approved secret-safe `psql` session to change the database role passwords with `ALTER ROLE`. Do not put literal passwords in shell history or command output.
4. Update the matching database URLs and Redis URL in the protected runtime configuration.
5. Restart only dependent application services as needed; do not remove the database volume.
6. Verify each role can authenticate and retains only its intended grants. Confirm the application connection principal remains `analyst_reader` and read-only settings remain enabled.
7. Rotate again if any old credential may have appeared in shell history or logs.

## Real LLM enablement checklist

1. Keep `USE_MOCK_LLM=true` until production access controls and cost controls are reviewed.
2. Store an OpenAI API key in a secret manager; set `USE_MOCK_LLM=false` and the configured model only in the backend runtime.
3. Confirm the missing-key path fails clearly and never silently falls back to mock mode.
4. Verify the backend's database URL uses `analyst_reader`, history uses `analyst_history`, and administrator credentials are not passed to agent SQL execution.
5. Align `REDIS_URL` with the live Redis password or disable Redis caching.
6. Add request authentication, conversation ownership checks, rate limits, bounded question size, LLM timeout/token/retry budgets, and spend monitoring before enabling access to untrusted users.
7. Test a real request and confirm SQL validation, plan consistency, server-side timeout, row limit, and read-only role behavior.
8. Configure Langfuse only if prompt/result data handling and redaction are approved.

## Proposed patch plan

1. `backend/app/routers/chat.py`, history router/service, and auth configuration: require an authenticated principal and enforce conversation ownership.
2. `docker-compose.yml`: remove public database/cache port exposure or bind only to loopback for local development; align Redis authentication.
3. PostgreSQL initialization/auth configuration: replace loopback `trust` with SCRAM and enable TLS for non-local deployment.
4. `.env.example`, settings/startup validation: avoid usable placeholder credentials and reject known defaults outside local development.
5. Backend request/LLM configuration: add bounded request sizes, rate limits, model timeout/token/retry budgets, and clear missing-key failure behavior.
6. SQL validator, API, eval runner, and MCP tools: add focused security tests covering parser bypasses, read-only role use, and query bounds.
7. Dockerfiles, `.dockerignore`, deployment configuration: verify non-root execution, pinned images, secret handling, private networking, and production TLS.
8. Add a repository and secret-scanning workflow before relying on Git history checks.
