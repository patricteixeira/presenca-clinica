-- Executar somente em uma base dedicada e com o proprietário do esquema.
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO presenca_web;
GRANT SELECT, INSERT, UPDATE ON patients, users, units TO presenca_web;
GRANT SELECT, INSERT, UPDATE, DELETE ON photo_usage, pending_approvals, sessions, user_mfa,
    patient_radiotherapy_procedures, setup_tokens, login_throttles TO presenca_web;
GRANT SELECT ON radiotherapy_procedures, audit_runtime_state TO presenca_web;
GRANT SELECT, INSERT ON audit_logs TO presenca_web;
REVOKE DELETE, UPDATE ON attendance_records FROM presenca_web;
GRANT SELECT, INSERT ON attendance_records TO presenca_web;
GRANT UPDATE (notes, exported_file) ON attendance_records TO presenca_web;
REVOKE UPDATE ON audit_chain_state FROM presenca_web;
GRANT SELECT ON audit_chain_state TO presenca_web;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO presenca_web;
