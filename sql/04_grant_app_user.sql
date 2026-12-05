-- =====================================================================
-- AI Lead Qualification Agent - give the application user access
-- Run as postgres, connected to the lead_qualification database,
-- AFTER 01 (schema) and 02 (seed):
--   psql -U postgres -d lead_qualification -f 04_grant_app_user.sql
-- =====================================================================

-- The app can use the lq schema and read/write data, but cannot create or drop tables.
-- Schema changes are run by postgres (or a separate migration user).
GRANT CONNECT ON DATABASE lead_qualification TO lq_app;
GRANT USAGE ON SCHEMA lq TO lq_app;

GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES    IN SCHEMA lq TO lq_app;
GRANT USAGE, SELECT                  ON ALL SEQUENCES IN SCHEMA lq TO lq_app;
GRANT EXECUTE                        ON ALL FUNCTIONS IN SCHEMA lq TO lq_app;

-- Tables, sequences and functions created later by postgres get the same rights
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA lq
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO lq_app;
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA lq
  GRANT USAGE, SELECT ON SEQUENCES TO lq_app;
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA lq
  GRANT EXECUTE ON FUNCTIONS TO lq_app;

-- So the app finds lq tables without writing "lq." every time
ALTER ROLE lq_app IN DATABASE lead_qualification SET search_path = lq, public;
