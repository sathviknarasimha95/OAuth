CREATE TABLE IF NOT EXISTS audit_events (
    id          BIGSERIAL PRIMARY KEY,
    ts          TIMESTAMPTZ NOT NULL DEFAULT now(),
    request_id  UUID         NOT NULL,
    user_login  TEXT         NOT NULL,
    action      TEXT         NOT NULL,
    resource    TEXT,
    result      TEXT         NOT NULL CHECK (result IN ('success', 'denied', 'error')),
    metadata    JSONB
);

CREATE INDEX IF NOT EXISTS idx_audit_ts        ON audit_events (ts DESC);
CREATE INDEX IF NOT EXISTS idx_audit_user_ts   ON audit_events (user_login, ts DESC);
