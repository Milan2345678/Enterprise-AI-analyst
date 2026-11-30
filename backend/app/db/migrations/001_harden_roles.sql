ALTER TABLE conversations
    ADD COLUMN IF NOT EXISTS access_token_hash TEXT;

SELECT format(
    'REVOKE TEMPORARY ON DATABASE %I FROM PUBLIC',
    current_database()
)
\gexec

REVOKE CREATE ON SCHEMA public FROM PUBLIC;

ALTER ROLE analyst_reader SET default_transaction_read_only = on;
ALTER ROLE analyst_reader SET statement_timeout = '10s';
ALTER ROLE analyst_reader SET idle_in_transaction_session_timeout = '15s';

ALTER ROLE analyst_history SET statement_timeout = '10s';
ALTER ROLE analyst_history SET idle_in_transaction_session_timeout = '15s';
