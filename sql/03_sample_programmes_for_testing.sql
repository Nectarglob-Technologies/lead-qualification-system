-- =====================================================================
-- TEST DATA ONLY: sample programmes and eligibility rules.
-- In production these rows are entered in the admin screen or imported from a CSV.
-- Fees are illustrative.
-- =====================================================================
SET search_path = lq, public;

INSERT INTO lq.programme (code, name, university, level, mode, specialisations, duration_months, total_fee_inr, emi_from_inr, aliases) VALUES
 ('NVU-OMBA','Online MBA','NVU','pg','online','{Marketing,HR,Finance,Operations}',24,160000,6700,'{"online mba","mba online","distance mba"}'),
 ('NVU-PGC-HRM','PG Certificate in HR Management','NVU','certificate','online','{HR}',12,60000,5000,'{"hr certificate","pgc hrm"}');

INSERT INTO lq.programme_eligibility_rule (programme_code, min_qualification, min_graduation_pct, min_work_experience_years) VALUES
 ('NVU-OMBA','graduate',50,0),
 ('NVU-PGC-HRM','graduate',45,0);

INSERT INTO lq.intake (programme_code, name, starts_on, application_deadline) VALUES
 ('NVU-OMBA','January 2027','2027-01-05','2026-12-15'),
 ('NVU-OMBA','July 2027','2027-07-05','2027-06-15');
