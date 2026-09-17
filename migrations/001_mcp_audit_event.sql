-- Additive, repeatable PostgreSQL migration. No source data or credentials stored.
BEGIN;
CREATE TABLE IF NOT EXISTS mcp_audit_event (
 id BIGSERIAL PRIMARY KEY,
 occurred_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
 request_id VARCHAR(32) NOT NULL,
 event VARCHAR(40) NOT NULL,
 user_id INTEGER,
 api_token_id INTEGER,
 tool_name VARCHAR(64),
 duration_ms INTEGER,
 error_code VARCHAR(64),
 result_summary JSONB NOT NULL
);
CREATE INDEX IF NOT EXISTS mcp_audit_user_time ON mcp_audit_event(user_id, occurred_at);
CREATE INDEX IF NOT EXISTS mcp_audit_time ON mcp_audit_event(occurred_at);
COMMIT;
