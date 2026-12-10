-- Safe to run repeatedly.
CREATE SCHEMA IF NOT EXISTS meta;
CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS analytics;

CREATE TABLE IF NOT EXISTS meta.ingest_runs (
    run_id        bigserial PRIMARY KEY,
    dataset       text        NOT NULL,
    status        text        NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    scope         jsonb       NOT NULL,
    awards_found  integer     NOT NULL DEFAULT 0,
    awards_loaded integer     NOT NULL DEFAULT 0,
    awards_failed integer     NOT NULL DEFAULT 0,
    error         text,
    started_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now(),
    finished_at   timestamptz
);
-- The database, not the application, guarantees at most one run at a time
CREATE UNIQUE INDEX IF NOT EXISTS one_running_ingest
    ON meta.ingest_runs (status) WHERE status = 'running';

-- One row per award per run: what is pending, done or failed, and why
CREATE TABLE IF NOT EXISTS meta.ingest_awards (
    run_id      bigint      NOT NULL REFERENCES meta.ingest_runs,
    award_id    text        NOT NULL,
    status      text        NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'done', 'failed')),
    stage       text,                       -- which call failed: detail or transactions
    attempts    integer     NOT NULL DEFAULT 0,
    error       text,
    worker      text,                       -- thread that handled the latest attempt
    duration_ms integer,
    finished_at timestamptz,
    PRIMARY KEY (run_id, award_id)
);
CREATE INDEX IF NOT EXISTS ingest_awards_by_status ON meta.ingest_awards (run_id, status);

-- Raw API responses, untouched. One row per award per run.
CREATE TABLE IF NOT EXISTS raw.awards (
    run_id       bigint      NOT NULL REFERENCES meta.ingest_runs,
    award_id     text        NOT NULL,
    detail       jsonb       NOT NULL,
    transactions jsonb       NOT NULL,
    fetched_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, award_id)
);

-- Typed tables, filled from raw by transform.sql
CREATE TABLE IF NOT EXISTS analytics.awards (
    run_id               bigint NOT NULL REFERENCES meta.ingest_runs,
    award_id             text   NOT NULL,
    piid                 text,
    recipient_name       text,
    recipient_uei        text,
    awarding_office      text,
    naics_code           text,
    psc_code             text,
    date_signed          date,
    total_obligation     numeric,
    base_and_all_options numeric,
    number_of_offers     integer,
    extent_competed      text,
    set_aside            text,
    pricing_type         text,
    PRIMARY KEY (run_id, award_id)
);
-- Added later, so existing databases get them too. The agent answers from these first and
-- calls the live get_award tool only for awards or fields the baseline does not have.
ALTER TABLE analytics.awards ADD COLUMN IF NOT EXISTS description text;
ALTER TABLE analytics.awards ADD COLUMN IF NOT EXISTS solicitation_number text;
ALTER TABLE analytics.awards ADD COLUMN IF NOT EXISTS period_start date;
ALTER TABLE analytics.awards ADD COLUMN IF NOT EXISTS period_end date;

CREATE TABLE IF NOT EXISTS analytics.transactions (
    run_id              bigint NOT NULL REFERENCES meta.ingest_runs,
    award_id            text   NOT NULL,
    transaction_id      text   NOT NULL,
    modification_number text,
    action_date         date,
    action_type         text,
    amount              numeric,
    PRIMARY KEY (run_id, transaction_id)
);
CREATE INDEX IF NOT EXISTS transactions_by_award ON analytics.transactions (run_id, award_id);

-- The latest successful run of each dataset is the published one
CREATE OR REPLACE VIEW meta.current_runs AS
SELECT DISTINCT ON (dataset) dataset, run_id, finished_at
FROM meta.ingest_runs
WHERE status = 'succeeded'
ORDER BY dataset, run_id DESC;

-- Growth over the SAME 24 months for every award, so older ones get no extra time
CREATE OR REPLACE VIEW analytics.award_growth AS
WITH original AS (
    SELECT run_id, award_id, MIN(action_date) AS awarded_on, SUM(amount) AS original_obligation
    FROM analytics.transactions
    WHERE modification_number = '0'
    GROUP BY run_id, award_id
),
windowed AS (
    SELECT o.run_id, o.award_id, o.awarded_on, o.original_obligation,
           SUM(t.amount) AS obligation_at_24_months
    FROM original o
    JOIN analytics.transactions t
      ON t.run_id = o.run_id
     AND t.award_id = o.award_id
     AND t.action_date <= o.awarded_on + INTERVAL '24 months'
    GROUP BY o.run_id, o.award_id, o.awarded_on, o.original_obligation
)
SELECT c.dataset, w.run_id, w.award_id, a.piid, a.recipient_name, w.awarded_on,
       w.original_obligation, w.obligation_at_24_months,
       (w.obligation_at_24_months - w.original_obligation)
           / w.original_obligation AS growth_24m
FROM windowed w
JOIN meta.current_runs c USING (run_id)
JOIN analytics.awards a USING (run_id, award_id)
JOIN meta.ingest_runs r USING (run_id)
WHERE w.original_obligation > 0                                        -- can't divide by zero
  AND w.awarded_on + INTERVAL '24 months' <= r.started_at::date;       -- full window only

-- Saved API responses. Replaced on refresh, never appended.
CREATE SCHEMA IF NOT EXISTS cache;
CREATE TABLE IF NOT EXISTS cache.api_responses (
    key        text PRIMARY KEY,
    payload    jsonb       NOT NULL,
    fetched_at timestamptz NOT NULL DEFAULT now()
);

-- What the agents' SQL tool may see: current data only, and nothing else.
-- The read-only role is granted this schema and no other.
CREATE SCHEMA IF NOT EXISTS agent;

CREATE OR REPLACE VIEW agent.awards AS
SELECT c.dataset, a.* FROM analytics.awards a JOIN meta.current_runs c USING (run_id);

CREATE OR REPLACE VIEW agent.transactions AS
SELECT c.dataset, t.* FROM analytics.transactions t JOIN meta.current_runs c USING (run_id);

CREATE OR REPLACE VIEW agent.award_growth AS SELECT * FROM analytics.award_growth;

CREATE OR REPLACE VIEW agent.baseline_runs AS
SELECT c.dataset, c.run_id, c.finished_at AS built_at,
       (SELECT count(*) FROM analytics.awards a WHERE a.run_id = c.run_id) AS awards,
       r.scope
FROM meta.current_runs c JOIN meta.ingest_runs r USING (run_id);

COMMENT ON VIEW agent.awards IS 'One row per award in the current baseline. Amounts in USD. solicitation_number links an award to its bid documents.';
COMMENT ON VIEW agent.transactions IS 'Every change to an award; modification_number 0 is the original award.';
COMMENT ON VIEW agent.award_growth IS 'Obligation growth within 24 months of award, for awards with a full 24 months of history.';
COMMENT ON VIEW agent.baseline_runs IS 'When each dataset was last built, and what scope it covers.';
