REVOKE CREATE ON SCHEMA public FROM PUBLIC;

CREATE SCHEMA IF NOT EXISTS workspace AUTHORIZATION fbm_migrator;
CREATE SCHEMA IF NOT EXISTS finance AUTHORIZATION fbm_migrator;
CREATE SCHEMA IF NOT EXISTS audit AUTHORIZATION fbm_migrator;

REVOKE ALL ON SCHEMA workspace, finance, audit FROM PUBLIC;
GRANT USAGE ON SCHEMA workspace TO fbm_workspace;
GRANT USAGE ON SCHEMA finance TO fbm_finance;

SET ROLE fbm_migrator;

CREATE TABLE IF NOT EXISTS workspace.health_probe (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    marker text NOT NULL
);
INSERT INTO workspace.health_probe(singleton, marker)
VALUES (true, 'ready')
ON CONFLICT (singleton) DO UPDATE SET marker = EXCLUDED.marker;

CREATE TABLE IF NOT EXISTS finance.sensitive_rate (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    key_version integer NOT NULL,
    nonce bytea NOT NULL,
    encrypted_payload bytea NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

RESET ROLE;

GRANT SELECT ON workspace.health_probe TO fbm_workspace;
GRANT SELECT, INSERT, UPDATE ON finance.sensitive_rate TO fbm_finance;

ALTER DEFAULT PRIVILEGES FOR ROLE fbm_migrator IN SCHEMA workspace
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO fbm_workspace;
ALTER DEFAULT PRIVILEGES FOR ROLE fbm_migrator IN SCHEMA workspace
    GRANT USAGE, SELECT ON SEQUENCES TO fbm_workspace;
ALTER DEFAULT PRIVILEGES FOR ROLE fbm_migrator IN SCHEMA finance
    GRANT SELECT, INSERT, UPDATE ON TABLES TO fbm_finance;
ALTER DEFAULT PRIVILEGES FOR ROLE fbm_migrator IN SCHEMA finance
    GRANT USAGE, SELECT ON SEQUENCES TO fbm_finance;
