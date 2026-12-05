-- =====================================================================
-- AI Lead Qualification Agent - create a separate database and app user
-- Run as a PostgreSQL superuser, connected to the postgres database:
--   psql -U postgres -d postgres -f 00_create_database.sql
-- Change the password below before running.
-- =====================================================================

-- Application login used by the Lead Qualification backend
CREATE ROLE lq_app LOGIN PASSWORD 'change-me-strong-password';

-- The postgres superuser owns the database and runs schema changes;
-- lq_app only reads and writes data (see 04_grant_app_user.sql).
CREATE DATABASE lead_qualification
  ENCODING 'UTF8'
  TEMPLATE template0;

-- Next steps (in this order):
--   psql -U postgres -d lead_qualification -f 01_lead_qualification_schema.sql
--   psql -U postgres -d lead_qualification -f 02_lead_qualification_seed.sql
--   psql -U postgres -d lead_qualification -f 03_sample_programmes_for_testing.sql   (optional, test data)
--   psql -U postgres -d lead_qualification -f 04_grant_app_user.sql
