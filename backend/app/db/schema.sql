CREATE TABLE IF NOT EXISTS products (
    id BIGSERIAL PRIMARY KEY,
    sku TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    price NUMERIC(12, 2) NOT NULL CHECK (price >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS customers (
    id BIGSERIAL PRIMARY KEY,
    segment TEXT NOT NULL,
    region TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS orders (
    id BIGSERIAL PRIMARY KEY,
    customer_id BIGINT NOT NULL REFERENCES customers(id),
    ordered_at TIMESTAMPTZ NOT NULL,
    status TEXT NOT NULL,
    channel TEXT NOT NULL,
    total_amount NUMERIC(12, 2) NOT NULL CHECK (total_amount >= 0)
);

CREATE TABLE IF NOT EXISTS order_items (
    id BIGSERIAL PRIMARY KEY,
    order_id BIGINT NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    product_id BIGINT NOT NULL REFERENCES products(id),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    unit_price NUMERIC(12, 2) NOT NULL CHECK (unit_price >= 0),
    line_total NUMERIC(12, 2) NOT NULL CHECK (line_total >= 0)
);

CREATE TABLE IF NOT EXISTS campaigns (
    id BIGSERIAL PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    channel TEXT NOT NULL,
    platform TEXT NOT NULL,
    objective TEXT NOT NULL,
    keywords TEXT[] NOT NULL DEFAULT '{}',
    bid_amount NUMERIC(10, 2) NOT NULL CHECK (bid_amount >= 0),
    is_active BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE TABLE IF NOT EXISTS daily_campaign_metrics (
    id BIGSERIAL PRIMARY KEY,
    campaign_id BIGINT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    metric_date DATE NOT NULL,
    spend NUMERIC(12, 2) NOT NULL CHECK (spend >= 0),
    impressions INTEGER NOT NULL CHECK (impressions >= 0),
    clicks INTEGER NOT NULL CHECK (clicks >= 0),
    sales NUMERIC(12, 2) NOT NULL CHECK (sales >= 0),
    roas NUMERIC(10, 4) GENERATED ALWAYS AS (
        CASE WHEN spend > 0 THEN sales / spend ELSE 0 END
    ) STORED,
    UNIQUE (campaign_id, metric_date)
);

CREATE TABLE IF NOT EXISTS campaign_change_log (
    id BIGSERIAL PRIMARY KEY,
    campaign_id BIGINT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    changed_at DATE NOT NULL,
    setting TEXT NOT NULL CHECK (setting IN ('keyword', 'bid')),
    previous_value TEXT NOT NULL,
    new_value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS conversations (
    id UUID PRIMARY KEY,
    access_token_hash TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS conversation_messages (
    id BIGSERIAL PRIMARY KEY,
    conversation_id UUID NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant', 'tool')),
    content TEXT NOT NULL,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_orders_ordered_at ON orders(ordered_at);
CREATE INDEX IF NOT EXISTS idx_orders_customer ON orders(customer_id);
CREATE INDEX IF NOT EXISTS idx_order_items_order ON order_items(order_id);
CREATE INDEX IF NOT EXISTS idx_daily_metrics_date ON daily_campaign_metrics(metric_date);
CREATE INDEX IF NOT EXISTS idx_campaign_changes_date
    ON campaign_change_log(campaign_id, changed_at);
CREATE INDEX IF NOT EXISTS idx_conversation_messages_conversation
    ON conversation_messages(conversation_id, created_at);

GRANT SELECT ON products, customers, orders, order_items, campaigns,
    daily_campaign_metrics, campaign_change_log TO analyst_reader;
GRANT SELECT, INSERT, UPDATE ON conversations, conversation_messages TO analyst_history;
GRANT USAGE, SELECT ON SEQUENCE conversation_messages_id_seq TO analyst_history;
GRANT USAGE ON SCHEMA public TO analyst_history;
GRANT SELECT ON conversations, conversation_messages TO analyst_history;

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
