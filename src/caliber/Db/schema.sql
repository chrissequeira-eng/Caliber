-- Caliber schema. Safe to apply more than once (IF NOT EXISTS).
-- All timestamps are TIMESTAMPTZ and hold UTC. There are no now() defaults:
-- the application supplies times from its (frozen) clock so runs are reproducible.

CREATE TABLE IF NOT EXISTS events (
    id        INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    title     TEXT        NOT NULL,
    start_at  TIMESTAMPTZ NOT NULL,
    end_at    TIMESTAMPTZ NOT NULL,
    attendees TEXT[]      NOT NULL DEFAULT '{}',
    CONSTRAINT events_end_after_start CHECK (end_at > start_at)
);

CREATE TABLE IF NOT EXISTS tasks (
    id       INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    title    TEXT NOT NULL,
    due_date DATE,
    priority TEXT NOT NULL DEFAULT 'medium' CHECK (priority IN ('low', 'medium', 'high')),
    status   TEXT NOT NULL DEFAULT 'open'   CHECK (status IN ('open', 'done'))
);

CREATE TABLE IF NOT EXISTS notes (
    id         INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    title      TEXT,
    body       TEXT        NOT NULL,
    created_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS contacts (
    id    INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name  TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS drafts (
    id         INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    to_email   TEXT        NOT NULL,
    subject    TEXT        NOT NULL,
    body       TEXT        NOT NULL,
    created_at TIMESTAMPTZ NOT NULL
);

-- send_draft writes a row here and sends nothing. A draft can be queued only once.
CREATE TABLE IF NOT EXISTS outbox (
    id        INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    draft_id  INTEGER     NOT NULL UNIQUE REFERENCES drafts (id) ON DELETE CASCADE,
    queued_at TIMESTAMPTZ NOT NULL
);