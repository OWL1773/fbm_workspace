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
END
$verification$;

