-- 001 initial (PostgreSQL dialect reference; Alembic version is authoritative)
CREATE TABLE agents (
  agent_id VARCHAR(64) PRIMARY KEY, display_name VARCHAR(200) NOT NULL, provider VARCHAR(200) NOT NULL,
  product_version VARCHAR(100), adapter_type VARCHAR(32) NOT NULL, status VARCHAR(32) NOT NULL DEFAULT 'unverified',
  auth_method VARCHAR(32) NOT NULL DEFAULT 'manual', secret_ref VARCHAR(300),
  scopes JSONB NOT NULL DEFAULT '[]', limits JSONB NOT NULL DEFAULT '{}', known_limits JSONB NOT NULL DEFAULT '[]',
  verified_at TIMESTAMPTZ, revision INTEGER NOT NULL DEFAULT 1, created_at TIMESTAMPTZ NOT NULL, updated_at TIMESTAMPTZ NOT NULL);
CREATE TABLE agent_capabilities (
  id VARCHAR(32) PRIMARY KEY, agent_id VARCHAR(64) NOT NULL REFERENCES agents(agent_id) ON DELETE CASCADE,
  name VARCHAR(100) NOT NULL, direction VARCHAR(32) NOT NULL, verified BOOLEAN NOT NULL DEFAULT FALSE,
  evidence_url VARCHAR(500), supports_status BOOLEAN NOT NULL, supports_result BOOLEAN NOT NULL, supports_cancel BOOLEAN NOT NULL,
  supports_stream BOOLEAN NOT NULL, supports_webhook BOOLEAN NOT NULL, notes TEXT NOT NULL,
  UNIQUE (agent_id, name, direction));
CREATE TABLE audit_log (
  id VARCHAR(32) PRIMARY KEY, actor VARCHAR(100) NOT NULL, action VARCHAR(100) NOT NULL, agent_id VARCHAR(64),
  detail JSONB NOT NULL, created_at TIMESTAMPTZ NOT NULL);
CREATE TABLE manual_handoffs (
  provider_ref VARCHAR(64) PRIMARY KEY, agent_id VARCHAR(64) NOT NULL, task_id VARCHAR(64) NOT NULL,
  objective TEXT NOT NULL, task_card TEXT NOT NULL, status VARCHAR(32) NOT NULL, returned_result JSONB,
  created_at TIMESTAMPTZ NOT NULL, updated_at TIMESTAMPTZ NOT NULL);
