-- SupportDesk Copilot schema
-- All data in this database is fictional (Brightpath Learning is a made-up company).
--
-- Re-runnable: drops and recreates everything, so `seed` always gives a clean state.

DROP TABLE IF EXISTS tickets;
DROP TABLE IF EXISTS help_articles;
DROP TABLE IF EXISTS staff_users;
DROP TABLE IF EXISTS schools;

-- Customer schools. The last three columns are BILLING fields.
-- Only the finance role may see them: see mcp-server/src/permissions.ts.
CREATE TABLE schools (
    id               INTEGER PRIMARY KEY,
    name             TEXT        NOT NULL,
    plan             TEXT        NOT NULL CHECK (plan IN ('starter', 'standard', 'premium')),
    account_manager  TEXT        NOT NULL,
    -- billing fields (finance only) ------------------------------------
    billing_status   TEXT        NOT NULL CHECK (billing_status IN ('paid', 'overdue', 'trial', 'cancelled')),
    renewal_date     DATE        NOT NULL,
    annual_fee_usd   NUMERIC(10, 2) NOT NULL
);

-- Knowledge base the copilot cites from.
CREATE TABLE help_articles (
    id            INTEGER PRIMARY KEY,
    title         TEXT        NOT NULL,
    body          TEXT        NOT NULL,
    product_area  TEXT        NOT NULL,
    updated_at    DATE        NOT NULL,
    -- Full-text search vector, kept in sync automatically by Postgres.
    -- Title matches are weighted higher ('A') than body matches ('B').
    search_vector tsvector GENERATED ALWAYS AS (
        setweight(to_tsvector('english', title), 'A') ||
        setweight(to_tsvector('english', body), 'B')
    ) STORED
);

CREATE INDEX help_articles_search_idx ON help_articles USING GIN (search_vector);

-- Incoming support tickets from school admins.
CREATE TABLE tickets (
    id          INTEGER PRIMARY KEY,
    school_id   INTEGER     NOT NULL REFERENCES schools (id),
    subject     TEXT        NOT NULL,
    body        TEXT        NOT NULL,
    status      TEXT        NOT NULL CHECK (status IN ('open', 'pending', 'closed')),
    created_at  TIMESTAMPTZ NOT NULL
);

CREATE INDEX tickets_status_idx ON tickets (status, created_at);

-- Brightpath staff who use the copilot.
CREATE TABLE staff_users (
    id    INTEGER PRIMARY KEY,
    name  TEXT NOT NULL,
    role  TEXT NOT NULL CHECK (role IN ('support', 'finance'))
);
