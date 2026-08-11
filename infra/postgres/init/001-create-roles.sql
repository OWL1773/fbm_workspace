DO $roles$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'fbm_migrator') THEN
        CREATE ROLE fbm_migrator NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'fbm_workspace') THEN
        CREATE ROLE fbm_workspace NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'fbm_finance') THEN
        CREATE ROLE fbm_finance NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'fbm_audit_writer') THEN
        CREATE ROLE fbm_audit_writer NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'fbm_audit_reader') THEN
        CREATE ROLE fbm_audit_reader NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'fbm_readonly_adapter') THEN
        CREATE ROLE fbm_readonly_adapter NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'fbm_backup') THEN
        CREATE ROLE fbm_backup NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
    END IF;
END
$roles$;

ALTER ROLE fbm_migrator LOGIN PASSWORD :'migrator_password';
ALTER ROLE fbm_workspace LOGIN PASSWORD :'workspace_password';
ALTER ROLE fbm_finance LOGIN PASSWORD :'finance_password';
ALTER ROLE fbm_audit_writer LOGIN PASSWORD :'audit_writer_password';
ALTER ROLE fbm_audit_reader LOGIN PASSWORD :'audit_reader_password';
ALTER ROLE fbm_readonly_adapter LOGIN PASSWORD :'readonly_adapter_password';
ALTER ROLE fbm_backup LOGIN PASSWORD :'backup_password';
GRANT pg_read_all_data TO fbm_backup;
