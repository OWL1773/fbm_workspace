CREATE EXTENSION IF NOT EXISTS pgcrypto WITH SCHEMA public;

SET ROLE fbm_migrator;

CREATE TABLE IF NOT EXISTS audit.event (
    sequence_no bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    id uuid NOT NULL UNIQUE,
    timestamp timestamptz NOT NULL,
    payload jsonb NOT NULL,
    previous_event_hash text,
    event_hash text NOT NULL CHECK (length(event_hash) = 64)
);

CREATE OR REPLACE FUNCTION audit.reject_event_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $function$
BEGIN
    RAISE EXCEPTION 'audit events are immutable' USING ERRCODE = '42501';
END
$function$;

DROP TRIGGER IF EXISTS audit_event_immutable ON audit.event;
CREATE TRIGGER audit_event_immutable
BEFORE UPDATE OR DELETE ON audit.event
FOR EACH ROW EXECUTE FUNCTION audit.reject_event_mutation();

CREATE OR REPLACE FUNCTION audit.append_event(input_payload jsonb)
RETURNS uuid
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, audit
AS $function$
DECLARE
    new_id uuid := public.gen_random_uuid();
    event_timestamp timestamptz := clock_timestamp();
    previous_hash text;
    next_hash text;
    canonical_timestamp text;
BEGIN
    IF input_payload IS NULL OR jsonb_typeof(input_payload) <> 'object' THEN
        RAISE EXCEPTION 'audit payload must be a JSON object' USING ERRCODE = '22023';
    END IF;

    PERFORM pg_advisory_xact_lock(hashtextextended('fbm.audit.event-chain', 0));
    SELECT event_hash INTO previous_hash
    FROM audit.event
    ORDER BY sequence_no DESC
    LIMIT 1;

    canonical_timestamp := to_char(
        event_timestamp AT TIME ZONE 'UTC',
        'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'
    );
    next_hash := encode(
        public.digest(
            convert_to(
                coalesce(previous_hash, '') || new_id::text || canonical_timestamp || input_payload::text,
                'UTF8'
            ),
            'sha256'
        ),
        'hex'
    );

    INSERT INTO audit.event(id, timestamp, payload, previous_event_hash, event_hash)
    VALUES (new_id, event_timestamp, input_payload, previous_hash, next_hash);
    RETURN new_id;
END
$function$;

RESET ROLE;

REVOKE ALL ON SCHEMA audit FROM PUBLIC;
REVOKE ALL ON TABLE audit.event FROM PUBLIC, fbm_audit_writer, fbm_audit_reader, fbm_workspace, fbm_finance;
REVOKE ALL ON FUNCTION audit.append_event(jsonb) FROM PUBLIC;
GRANT USAGE ON SCHEMA audit TO fbm_audit_writer;
GRANT EXECUTE ON FUNCTION audit.append_event(jsonb) TO fbm_audit_writer;
GRANT USAGE ON SCHEMA audit TO fbm_audit_reader;
GRANT SELECT ON TABLE audit.event TO fbm_audit_reader;
