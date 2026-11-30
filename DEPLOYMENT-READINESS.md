# Deployment readiness

This project is prepared for local development only. No deployment has been performed. Complete the items below before exposing it beyond a trusted development network.

## Identity and conversation ownership

- Integrate an OIDC provider and validate issuer, audience, signature, expiry, and authorization on every API request.
- Replace bearer conversation capabilities with authenticated user ownership and enforce ownership for conversation reads and writes.
- Decide tenant boundaries before enabling multiple organizations. The current analytics role is shared and row-level security is intentionally not enabled for this single-tenant sample.

## Secrets and database

- Store database, Redis, and OpenAI credentials in AWS Secrets Manager (or an equivalent managed secret store); inject them at runtime and rotate them.
- Do not use the example passwords or put production secrets in `.env`, images, build arguments, logs, or source control.
- Use distinct least-privilege runtime, conversation-history, and migration identities. Keep seed and migration credentials out of the API task.
- Use managed PostgreSQL with encryption, private networking, automated backups, point-in-time recovery, and a tested restore procedure.
- Keep PostgreSQL and Redis in private subnets. Permit access only from the application security group and avoid public database/cache endpoints.

## Network, TLS, and browser policy

- Terminate TLS at an Application Load Balancer or trusted ingress, redirect HTTP to HTTPS, and configure HSTS there after confirming all relevant hostnames are HTTPS-only.
- Keep the API, PostgreSQL, Redis, and any MCP stdio process off public listeners. Restrict ingress to the required application and operator paths.
- Set `CORS_ORIGINS` to the exact production browser origins as a JSON list, for example `["https://analyst.example.com"]`; do not use `*`.
- The app applies baseline security headers and a process-local per-client chat limit. Add a shared gateway/WAF or distributed limiter for multi-instance deployments.

## Operations and launch checklist

- Configure structured log collection, request-ID propagation, alerting for elevated 4xx/5xx rates, provider failures, query timeouts, saturation, and database/Redis health.
- Set service-level objectives and budget alerts for model usage. Keep prompts, credentials, conversation tokens, and result rows out of telemetry.
- Configure health-based rolling deployments, image scanning, dependency updates, and a rollback procedure.
- Verify backup restoration, credential rotation, OIDC authorization, rate limits, CORS, TLS, query timeouts, and incident response in staging.
- Review data retention, privacy, and audit requirements; document who can access analytics and conversation history.
- Run backend tests, frontend lint/build, the mock evaluation suite, dependency/security scans, and production configuration checks before launch.
- Reassess row-level security and per-tenant data isolation before introducing multiple customers.

## Current limitations

- The in-memory rate limiter is per-process and is not shared across replicas; upstream enforcement is required in production.
- Conversation tokens are capabilities, not user identity. Authenticated ownership and tenant isolation remain future work.
- The default sample dataset is synthetic. Production source-data quality, retention, and access policies need separate review.
- The application has not been deployed or validated in AWS.
