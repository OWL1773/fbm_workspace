DO $verification$
BEGIN
    IF has_table_privilege('fbm_workspace', 'finance.sensitive_rate', 'SELECT') THEN
        RAISE EXCEPTION 'fbm_workspace must not read finance.sensitive_rate';
    END IF;
    IF has_table_privilege('fbm_finance', 'workspace.health_probe', 'SELECT') THEN
        RAISE EXCEPTION 'fbm_finance must not read workspace.health_probe';
    END IF;
    IF has_table_privilege('fbm_audit_writer', 'audit.event', 'UPDATE') OR
       has_table_privilege('fbm_audit_writer', 'audit.event', 'DELETE') THEN
        RAISE EXCEPTION 'fbm_audit_writer must not mutate audit.event';
    END IF;
    IF NOT has_function_privilege('fbm_audit_writer', 'audit.append_event(jsonb)', 'EXECUTE') THEN
        RAISE EXCEPTION 'fbm_audit_writer must execute audit.append_event';
    END IF;
    IF NOT has_table_privilege('fbm_audit_reader', 'audit.event', 'SELECT') OR
       has_table_privilege('fbm_audit_reader', 'audit.event', 'UPDATE') OR
       has_table_privilege('fbm_audit_reader', 'audit.event', 'DELETE') THEN
        RAISE EXCEPTION 'fbm_audit_reader must have read-only audit access';
    END IF;
    IF NOT pg_has_role('fbm_backup', 'pg_read_all_data', 'MEMBER') OR
       NOT has_table_privilege('fbm_backup', 'finance.sensitive_rate', 'SELECT') OR
       has_table_privilege('fbm_backup', 'finance.sensitive_rate', 'INSERT') OR
       has_table_privilege('fbm_backup', 'workspace.health_probe', 'UPDATE') OR
       has_table_privilege('fbm_backup', 'audit.event', 'DELETE') THEN
        RAISE EXCEPTION 'fbm_backup must be read-only across the backup scope';
    END IF;
END
$verification$;
