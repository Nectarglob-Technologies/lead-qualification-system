-- =====================================================================
-- AI Lead Qualification Agent - database schema
-- Target: PostgreSQL 14+ with pgvector, in its own database (lead_qualification).
-- Standalone project: it owns its programme catalogue, eligibility rules and
-- knowledge base, and depends on no other application.
-- Run 00_create_database.sql first, then this file connected to that database.
--
-- Sections
--   0. Extensions, schema, helper functions
--   1. People (staff: admins, managers, counsellors)
--   1b. Programme catalogue: programmes, eligibility rules, offers
--   2. Configuration (the rulebook): data points, questions, answer points,
--      scoring versions, engagement rules, override rules, per-programme rules,
--      intakes, message templates, cadences, campaigns
--   3. Lead data: leads, source records, contact checks, consent, suppression,
--      CRM history
--   4. Outreach: campaign enrolments, conversations, touchpoints, messages, calls
--   5. Qualification: answers, eligibility, AI analysis, score history
--   6. Counsellor workflow: assignments, dispositions, callbacks
--   7. Integration and audit: integration sync log (CRM and channel providers), audit log
--   7b. Knowledge base: documents, chunks with embeddings, hybrid search function
--   8. Views: counsellor queue, lead funnel
-- =====================================================================

-- ---------------------------------------------------------------------
-- 0. Extensions, schema, helpers
-- ---------------------------------------------------------------------
CREATE EXTENSION IF NOT EXISTS citext;    -- case-insensitive email
CREATE EXTENSION IF NOT EXISTS pg_trgm;   -- fuzzy name matching for de-duplication
-- gen_random_uuid() is built into PostgreSQL 13+; no pgcrypto needed.
CREATE EXTENSION IF NOT EXISTS vector;   -- pgvector: embeddings for the knowledge base (section 7b)

CREATE SCHEMA IF NOT EXISTS lq;
SET search_path = lq, public;

CREATE OR REPLACE FUNCTION lq.touch_updated_at() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  NEW.updated_at := now();
  RETURN NEW;
END $$;

-- ---------------------------------------------------------------------
-- 1. People
-- ---------------------------------------------------------------------
CREATE TABLE lq.staff_user (
  id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  full_name         text        NOT NULL,
  email             citext      NOT NULL UNIQUE,
  phone_e164        text,
  role              text        NOT NULL CHECK (role IN ('admin','manager','counsellor')),
  languages         text[]      NOT NULL DEFAULT '{en}',      -- e.g. {en,hi,ta}
  programme_codes   text[]      NOT NULL DEFAULT '{}',        -- programmes this counsellor handles; empty = all
  max_open_leads    int         NOT NULL DEFAULT 40 CHECK (max_open_leads >= 0),
  crm_user_id       text,                                     -- id of the same person in the client CRM
  is_available      boolean     NOT NULL DEFAULT true,        -- on shift / accepting leads
  is_active         boolean     NOT NULL DEFAULT true,
  created_at        timestamptz NOT NULL DEFAULT now(),
  updated_at        timestamptz NOT NULL DEFAULT now()
);
CREATE TRIGGER trg_staff_user_updated BEFORE UPDATE ON lq.staff_user
  FOR EACH ROW EXECUTE FUNCTION lq.touch_updated_at();

-- ---------------------------------------------------------------------
-- 1b. Programme catalogue (master data, managed in this project's admin screen)
-- ---------------------------------------------------------------------
CREATE TABLE lq.programme (
  code              text PRIMARY KEY,                         -- e.g. NVU-OMBA
  name              text        NOT NULL,
  university        text,
  level             text CHECK (level IN ('ug','pg','diploma','certificate','executive')),
  mode              text CHECK (mode IN ('online','hybrid','campus','distance')),
  specialisations   text[]      NOT NULL DEFAULT '{}',
  duration_months   int,
  total_fee_inr     numeric(12,2),
  emi_from_inr      numeric(12,2),
  aliases           text[]      NOT NULL DEFAULT '{}',        -- names used in CRM leads: "online mba", "MBA online"
  description       text,
  accreditations    text[]      NOT NULL DEFAULT '{}',        -- e.g. {UGC-DEB,AICTE,NAAC A+}
  brochure_url      text,
  is_active         boolean     NOT NULL DEFAULT true,
  created_by        uuid REFERENCES lq.staff_user(id),
  created_at        timestamptz NOT NULL DEFAULT now(),
  updated_at        timestamptz NOT NULL DEFAULT now()
);
CREATE TRIGGER trg_programme_updated BEFORE UPDATE ON lq.programme
  FOR EACH ROW EXECUTE FUNCTION lq.touch_updated_at();

CREATE TABLE lq.programme_eligibility_rule (
  id                         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  programme_code             text NOT NULL REFERENCES lq.programme(code) ON DELETE CASCADE,
  min_qualification          text CHECK (min_qualification IN ('10th','12th','diploma','graduate','postgraduate')),
  min_graduation_pct         numeric(5,2),
  min_work_experience_years  numeric(4,1),
  min_age                    int,
  other_rules                jsonb NOT NULL DEFAULT '{}'::jsonb,  -- extra conditions, e.g. {"stream":["commerce","science"]}
  notes                      text,                                -- shown to counsellors for edge cases
  updated_at                 timestamptz NOT NULL DEFAULT now(),
  UNIQUE (programme_code)
);
CREATE TRIGGER trg_programme_eligibility_updated BEFORE UPDATE ON lq.programme_eligibility_rule
  FOR EACH ROW EXECUTE FUNCTION lq.touch_updated_at();

-- Offers the agent may mention (scholarships, early-bird discounts): hooks for the cadence
CREATE TABLE lq.offer (
  id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  code            text NOT NULL UNIQUE,                       -- early_bird_jan27
  programme_code  text REFERENCES lq.programme(code) ON DELETE CASCADE,  -- NULL = all programmes
  title           text NOT NULL,                              -- Early-bird scholarship up to Rs 15,000
  description     text,
  terms           text,
  valid_from      date,
  valid_to        date,
  is_active       boolean NOT NULL DEFAULT true,
  created_at      timestamptz NOT NULL DEFAULT now(),
  CHECK (valid_to IS NULL OR valid_from IS NULL OR valid_to >= valid_from)
);

-- ---------------------------------------------------------------------
-- 2. Configuration (the rulebook)
-- ---------------------------------------------------------------------

-- 2.1 What the agent collects
CREATE TABLE lq.data_point (
  id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  code             text    NOT NULL UNIQUE,                   -- e.g. fee_fit
  label            text    NOT NULL,                          -- e.g. Fee comfort
  dimension        text    NOT NULL CHECK (dimension IN
                     ('eligibility','budget','authority','need','timeline','profile')),
  parameter_code   text,                                      -- e.g. B1, A2, N3 (groups points inside a dimension)
  value_type       text    NOT NULL CHECK (value_type IN ('choice','number','text','date','boolean')),
  max_points       numeric(6,2) NOT NULL DEFAULT 0 CHECK (max_points >= 0),
  is_required      boolean NOT NULL DEFAULT false,
  extraction_hint  text,                                      -- instruction the LLM uses to extract this field
  sort_order       int     NOT NULL DEFAULT 100,              -- order the agent asks in
  is_active        boolean NOT NULL DEFAULT true,
  created_at       timestamptz NOT NULL DEFAULT now(),
  updated_at       timestamptz NOT NULL DEFAULT now()
);
CREATE TRIGGER trg_data_point_updated BEFORE UPDATE ON lq.data_point
  FOR EACH ROW EXECUTE FUNCTION lq.touch_updated_at();

-- 2.2 Possible answers and their points
CREATE TABLE lq.answer_option (
  id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  data_point_id  bigint  NOT NULL REFERENCES lq.data_point(id) ON DELETE CASCADE,
  code           text    NOT NULL,                            -- e.g. emi
  label          text    NOT NULL,                            -- e.g. Can pay through EMI
  points         numeric(6,2) NOT NULL DEFAULT 0,
  is_disqualifier boolean NOT NULL DEFAULT false,             -- e.g. "can't afford any programme"
  sort_order     int     NOT NULL DEFAULT 100,
  is_active      boolean NOT NULL DEFAULT true,
  UNIQUE (data_point_id, code)
);

-- 2.3 How each data point is asked, per language and channel
CREATE TABLE lq.question (
  id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  data_point_id  bigint  NOT NULL REFERENCES lq.data_point(id) ON DELETE CASCADE,
  language       text    NOT NULL DEFAULT 'en',               -- en, hi, hinglish, ta ...
  channel        text    NOT NULL DEFAULT 'any' CHECK (channel IN ('any','whatsapp','voice','sms','email','webchat')),
  question_text  text    NOT NULL,
  quick_replies  jsonb   NOT NULL DEFAULT '[]'::jsonb,        -- ["Myself","With family","Parents decide"]
  is_active      boolean NOT NULL DEFAULT true,
  UNIQUE (data_point_id, language, channel)
);

-- 2.4 Versioned scoring settings (weights, engagement limits, tier cut-offs)
CREATE TABLE lq.scoring_config (
  id                 bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  version_label      text    NOT NULL,                        -- v1, v2 ...
  programme_code     text REFERENCES lq.programme(code),      -- NULL = default for all programmes
  status             text    NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','active','retired')),
  weight_budget      numeric(4,3) NOT NULL,
  weight_authority   numeric(4,3) NOT NULL,
  weight_need        numeric(4,3) NOT NULL,
  weight_timeline    numeric(4,3) NOT NULL,
  engagement_min     numeric(5,2) NOT NULL DEFAULT -15,
  engagement_max     numeric(5,2) NOT NULL DEFAULT 10,
  hot_min            numeric(5,2) NOT NULL DEFAULT 75,
  warm_min           numeric(5,2) NOT NULL DEFAULT 50,
  nurture_min        numeric(5,2) NOT NULL DEFAULT 25,
  score_band_size    int     NOT NULL DEFAULT 5,              -- used by the counsellor queue ordering
  notes              text,
  created_by         uuid REFERENCES lq.staff_user(id),
  approved_by        uuid REFERENCES lq.staff_user(id),
  created_at         timestamptz NOT NULL DEFAULT now(),
  activated_at       timestamptz,
  retired_at         timestamptz,
  CONSTRAINT weights_sum_to_one CHECK
    (round(weight_budget + weight_authority + weight_need + weight_timeline, 3) = 1.000),
  CONSTRAINT tiers_in_order CHECK (hot_min > warm_min AND warm_min > nurture_min AND nurture_min >= 0),
  UNIQUE (version_label, programme_code)
);
-- Only one active config per programme (and one default)
CREATE UNIQUE INDEX ux_scoring_config_one_active
  ON lq.scoring_config (COALESCE(programme_code, '*')) WHERE status = 'active';

-- 2.5 Engagement adjustments (belong to a config version)
CREATE TABLE lq.engagement_rule (
  id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  config_id    bigint  NOT NULL REFERENCES lq.scoring_config(id) ON DELETE CASCADE,
  code         text    NOT NULL,                              -- fast_reply, asked_questions ...
  description  text    NOT NULL,
  condition    jsonb   NOT NULL,                              -- evaluated by the scoring service
  points       numeric(5,2) NOT NULL,
  is_active    boolean NOT NULL DEFAULT true,
  UNIQUE (config_id, code)
);

-- 2.6 Override rules applied after the score (belong to a config version)
CREATE TABLE lq.override_rule (
  id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  config_id    bigint  NOT NULL REFERENCES lq.scoring_config(id) ON DELETE CASCADE,
  code         text    NOT NULL,                              -- callback_request, far_timeline ...
  description  text    NOT NULL,
  condition    jsonb   NOT NULL,
  effect       text    NOT NULL CHECK (effect IN ('min_tier','max_tier','close')),
  tier         text    CHECK (tier IN ('hot','warm','nurture','cold')),
  priority     int     NOT NULL DEFAULT 100,                  -- lower runs first
  is_active    boolean NOT NULL DEFAULT true,
  UNIQUE (config_id, code),
  CHECK (effect = 'close' OR tier IS NOT NULL)
);

-- 2.7 Per-programme differences in data points (e.g. Executive MBA asks managerial experience)
CREATE TABLE lq.programme_data_point (
  programme_code      text    NOT NULL REFERENCES lq.programme(code) ON DELETE CASCADE,
  data_point_id       bigint  NOT NULL REFERENCES lq.data_point(id) ON DELETE CASCADE,
  is_required         boolean,                                -- NULL = use data_point default
  max_points_override numeric(6,2),
  is_excluded         boolean NOT NULL DEFAULT false,         -- hide this data point for the programme
  PRIMARY KEY (programme_code, data_point_id)
);

-- 2.8 Intakes / batches (drives timeline points and queue deadline ordering)
CREATE TABLE lq.intake (
  id                    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  programme_code        text REFERENCES lq.programme(code),   -- NULL = applies to all programmes
  name                  text    NOT NULL,                     -- January 2027
  starts_on             date    NOT NULL,
  application_deadline  date,
  is_open               boolean NOT NULL DEFAULT true,
  UNIQUE (programme_code, name)
);

-- 2.9 Approved message templates (WhatsApp, SMS DLT, email, voice scripts)
CREATE TABLE lq.message_template (
  id                     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  code                   text    NOT NULL,                    -- mba_reconnect_d0
  channel                text    NOT NULL CHECK (channel IN ('whatsapp','sms','email','voice')),
  language               text    NOT NULL DEFAULT 'en',
  subject                text,                                -- email only
  body                   text    NOT NULL,                    -- with {{first_name}} style variables
  variables              text[]  NOT NULL DEFAULT '{}',
  provider_template_name text,                                -- WhatsApp template name at the provider
  dlt_template_id        text,                                -- SMS DLT template id
  approval_status        text    NOT NULL DEFAULT 'draft'
                           CHECK (approval_status IN ('draft','submitted','approved','rejected')),
  is_active              boolean NOT NULL DEFAULT true,
  created_at             timestamptz NOT NULL DEFAULT now(),
  UNIQUE (code, channel, language)
);

-- 2.10 Cadences (contact sequences) and their steps
CREATE TABLE lq.cadence (
  id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  name         text    NOT NULL UNIQUE,                       -- Default 7-day
  description  text,
  is_default   boolean NOT NULL DEFAULT false,
  is_active    boolean NOT NULL DEFAULT true,
  created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX ux_cadence_one_default ON lq.cadence (is_default) WHERE is_default;

CREATE TABLE lq.cadence_step (
  id                 bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  cadence_id         bigint NOT NULL REFERENCES lq.cadence(id) ON DELETE CASCADE,
  step_no            int    NOT NULL,
  day_offset         int    NOT NULL CHECK (day_offset >= 0),  -- days after enrolment
  channel            text   NOT NULL CHECK (channel IN ('whatsapp','sms','email','voice')),
  template_code      text   NOT NULL,                          -- resolved to lq.message_template by language
  window_start       time   NOT NULL DEFAULT '10:00',
  window_end         time   NOT NULL DEFAULT '19:00',
  max_attempts       int    NOT NULL DEFAULT 1 CHECK (max_attempts BETWEEN 1 AND 5),
  retry_gap_minutes  int    NOT NULL DEFAULT 240,
  condition          jsonb  NOT NULL DEFAULT '{}'::jsonb,      -- e.g. {"requires":"phone_valid"}
  UNIQUE (cadence_id, step_no),
  CHECK (window_end > window_start)
);

-- 2.11 Campaigns (a batch of leads worked with one cadence)
CREATE TABLE lq.campaign (
  id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  name            text    NOT NULL UNIQUE,
  description     text,
  cadence_id      bigint  NOT NULL REFERENCES lq.cadence(id),
  segment_filter  jsonb   NOT NULL DEFAULT '{}'::jsonb,        -- which leads: age, source, course ...
  is_pilot        boolean NOT NULL DEFAULT false,
  control_group_pct numeric(5,2) NOT NULL DEFAULT 0 CHECK (control_group_pct BETWEEN 0 AND 100),
  daily_lead_limit int,                                        -- throttle by counsellor capacity
  status          text    NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','running','paused','completed')),
  starts_at       timestamptz,
  ends_at         timestamptz,
  created_by      uuid REFERENCES lq.staff_user(id),
  created_at      timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------
-- 3. Lead data
-- ---------------------------------------------------------------------
CREATE TABLE lq.lead (
  id                   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  crm_lead_id          text UNIQUE,                            -- id in client CRM / import file
  full_name            text,
  first_name           text,
  email                citext,
  phone_e164           text,                                   -- +919876543210
  alt_phone_e164       text,
  city                 text,
  state                text,
  preferred_language   text,                                   -- detected or stated
  -- what we knew before outreach (from the CRM)
  lead_source          text,                                   -- facebook, google, website, portal, walkin ...
  source_campaign      text,
  enquiry_date         date,
  course_enquired      text,                                   -- free text from CRM
  programme_code       text REFERENCES lq.programme(code),    -- best-matching programme
  -- lifecycle
  status               text NOT NULL DEFAULT 'new' CHECK (status IN (
                         'new','excluded','ready','in_outreach','engaged','qualified',
                         'nurture','unresponsive','with_counsellor','enrolled','closed')),
  exclusion_reason     text,                                   -- duplicate, invalid_phone, dnd, opted_out, enrolled, active_with_counsellor
  close_reason         text,                                   -- not_interested, not_eligible, enrolled_elsewhere, wrong_contact ...
  do_not_contact       boolean NOT NULL DEFAULT false,
  merged_into_lead_id  uuid REFERENCES lq.lead(id),            -- set on duplicates that were merged
  -- outreach priority (before contact) and qualification (after contact)
  outreach_priority    int,                                    -- 0-100, decides contact order
  outreach_priority_breakdown jsonb,
  current_score        numeric(5,2),
  current_tier         text CHECK (current_tier IN ('hot','warm','nurture','cold','disqualified')),
  target_intake_id     bigint REFERENCES lq.intake(id),
  assigned_to          uuid REFERENCES lq.staff_user(id),
  campaign_id          bigint REFERENCES lq.campaign(id),
  is_control_group     boolean NOT NULL DEFAULT false,         -- pilot control group: not contacted by AI
  -- activity timestamps used by queue ordering and silence rules
  last_inbound_at      timestamptz,                            -- last reply from the student
  last_outbound_at     timestamptz,
  last_two_way_at      timestamptz,
  next_action_at       timestamptz,
  ai_summary           text,                                   -- latest 5-line summary for counsellors
  raw_import           jsonb,                                  -- original CRM row, untouched
  created_at           timestamptz NOT NULL DEFAULT now(),
  updated_at           timestamptz NOT NULL DEFAULT now()
);
CREATE TRIGGER trg_lead_updated BEFORE UPDATE ON lq.lead
  FOR EACH ROW EXECUTE FUNCTION lq.touch_updated_at();
CREATE INDEX ix_lead_phone        ON lq.lead (phone_e164);
CREATE INDEX ix_lead_email        ON lq.lead (email);
CREATE INDEX ix_lead_status       ON lq.lead (status);
CREATE INDEX ix_lead_tier_score   ON lq.lead (current_tier, current_score DESC);
CREATE INDEX ix_lead_assigned     ON lq.lead (assigned_to) WHERE assigned_to IS NOT NULL;
CREATE INDEX ix_lead_next_action  ON lq.lead (next_action_at) WHERE next_action_at IS NOT NULL;
CREATE INDEX ix_lead_priority     ON lq.lead (outreach_priority DESC) WHERE status = 'ready';
CREATE INDEX ix_lead_name_trgm    ON lq.lead USING gin (full_name gin_trgm_ops);

-- Every original CRM record behind a lead (keeps history when duplicates are merged)
CREATE TABLE lq.lead_source_record (
  id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  lead_id        uuid NOT NULL REFERENCES lq.lead(id) ON DELETE CASCADE,
  crm_lead_id    text,
  lead_source    text,
  source_campaign text,
  enquiry_date   date,
  course_enquired text,
  raw            jsonb,
  imported_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_lsr_lead ON lq.lead_source_record (lead_id);

-- Result of data-hygiene checks (Stage 1)
CREATE TABLE lq.lead_contact_check (
  lead_id          uuid PRIMARY KEY REFERENCES lq.lead(id) ON DELETE CASCADE,
  phone_valid      boolean,
  phone_line_type  text,                                       -- mobile, landline, unknown
  phone_active     boolean,                                    -- carrier / HLR lookup, if used
  whatsapp_available boolean,
  email_valid      boolean,
  dnd_registered   boolean,
  checked_at       timestamptz NOT NULL DEFAULT now(),
  details          jsonb
);

-- Consent per channel (DPDP Act / TRAI / WhatsApp opt-in evidence)
CREATE TABLE lq.consent_record (
  id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  lead_id      uuid NOT NULL REFERENCES lq.lead(id) ON DELETE CASCADE,
  channel      text NOT NULL CHECK (channel IN ('voice','whatsapp','sms','email','all')),
  purpose      text NOT NULL DEFAULT 'admissions_counselling',
  status       text NOT NULL CHECK (status IN ('granted','withdrawn')),
  source       text NOT NULL,                                  -- enquiry_form, whatsapp_optin, verbal_on_call, stop_keyword, counsellor
  evidence     jsonb,                                          -- form id, message id, call id ...
  recorded_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_consent_lead_channel ON lq.consent_record (lead_id, channel, recorded_at DESC);

-- Numbers / emails that must never be contacted, even if they reappear in a new import
CREATE TABLE lq.suppression_list (
  id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  phone_e164   text,
  email        citext,
  reason       text NOT NULL,                                  -- opted_out, complaint, wrong_number, legal
  created_at   timestamptz NOT NULL DEFAULT now(),
  CHECK (phone_e164 IS NOT NULL OR email IS NOT NULL)
);
CREATE UNIQUE INDEX ux_suppression_phone ON lq.suppression_list (phone_e164) WHERE phone_e164 IS NOT NULL;
CREATE UNIQUE INDEX ux_suppression_email ON lq.suppression_list (email) WHERE email IS NOT NULL;

-- Past call dispositions and counsellor notes imported from the CRM
CREATE TABLE lq.crm_history (
  id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  lead_id          uuid NOT NULL REFERENCES lq.lead(id) ON DELETE CASCADE,
  occurred_at      timestamptz,
  disposition      text,                                       -- call_back_later, no_answer, fees_too_high ...
  counsellor_name  text,
  notes            text,
  extracted        jsonb,                                      -- what the AI read from the note
  raw              jsonb
);
CREATE INDEX ix_crm_history_lead ON lq.crm_history (lead_id, occurred_at DESC);

-- ---------------------------------------------------------------------
-- 4. Outreach
-- ---------------------------------------------------------------------
CREATE TABLE lq.campaign_enrollment (
  id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  campaign_id    bigint NOT NULL REFERENCES lq.campaign(id) ON DELETE CASCADE,
  lead_id        uuid   NOT NULL REFERENCES lq.lead(id) ON DELETE CASCADE,
  cadence_id     bigint NOT NULL REFERENCES lq.cadence(id),
  current_step   int    NOT NULL DEFAULT 0,
  status         text   NOT NULL DEFAULT 'active'
                   CHECK (status IN ('active','stopped','completed')),
  stop_reason    text,                                         -- replied, opted_out, wrong_contact, assigned
  enrolled_at    timestamptz NOT NULL DEFAULT now(),
  next_step_at   timestamptz,
  completed_at   timestamptz,
  UNIQUE (campaign_id, lead_id)
);
CREATE INDEX ix_enrollment_due ON lq.campaign_enrollment (next_step_at) WHERE status = 'active';

-- One thread per lead per channel (WhatsApp, web chat, email)
CREATE TABLE lq.conversation (
  id                     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  lead_id                uuid NOT NULL REFERENCES lq.lead(id) ON DELETE CASCADE,
  channel                text NOT NULL CHECK (channel IN ('whatsapp','sms','email','webchat','voice')),
  status                 text NOT NULL DEFAULT 'open' CHECK (status IN ('open','closed')),
  agent_state            jsonb NOT NULL DEFAULT '{}'::jsonb,   -- LangGraph state: next question, pending items
  service_window_ends_at timestamptz,                          -- WhatsApp 24-hour window
  started_at             timestamptz NOT NULL DEFAULT now(),
  last_message_at        timestamptz
);
CREATE INDEX ix_conversation_lead ON lq.conversation (lead_id, channel);

-- Every outbound attempt and inbound event across channels (messages and calls)
CREATE TABLE lq.touchpoint (
  id                   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  lead_id              uuid   NOT NULL REFERENCES lq.lead(id) ON DELETE CASCADE,
  enrollment_id        bigint REFERENCES lq.campaign_enrollment(id) ON DELETE SET NULL,
  cadence_step_id      bigint REFERENCES lq.cadence_step(id),
  channel              text   NOT NULL CHECK (channel IN ('whatsapp','sms','email','voice','webchat')),
  direction            text   NOT NULL CHECK (direction IN ('outbound','inbound')),
  template_id          bigint REFERENCES lq.message_template(id),
  provider             text,                                   -- gupshup, exotel, msg91, acs ...
  provider_message_id  text,
  status               text   NOT NULL DEFAULT 'queued' CHECK (status IN
                         ('queued','sent','delivered','read','clicked','replied',
                          'answered','no_answer','busy','failed','bounced','cancelled')),
  error                text,
  attempt_no           int    NOT NULL DEFAULT 1,
  scheduled_at         timestamptz,
  sent_at              timestamptz,
  delivered_at         timestamptz,
  read_at              timestamptz,
  cost_inr             numeric(10,4),
  created_at           timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_touchpoint_lead     ON lq.touchpoint (lead_id, created_at DESC);
CREATE INDEX ix_touchpoint_provider ON lq.touchpoint (provider, provider_message_id);
CREATE INDEX ix_touchpoint_queue    ON lq.touchpoint (scheduled_at) WHERE status = 'queued';

-- Message-level content of conversations
CREATE TABLE lq.message (
  id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  conversation_id  bigint NOT NULL REFERENCES lq.conversation(id) ON DELETE CASCADE,
  lead_id          uuid   NOT NULL REFERENCES lq.lead(id) ON DELETE CASCADE,
  touchpoint_id    bigint REFERENCES lq.touchpoint(id) ON DELETE SET NULL,
  direction        text   NOT NULL CHECK (direction IN ('outbound','inbound')),
  sender           text   NOT NULL CHECK (sender IN ('student','agent','counsellor','system')),
  content_type     text   NOT NULL DEFAULT 'text' CHECK (content_type IN ('text','button','media','template')),
  content          text,
  payload          jsonb,                                      -- buttons, media URLs, provider payload
  language         text,
  created_at       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_message_conversation ON lq.message (conversation_id, created_at);
CREATE INDEX ix_message_lead         ON lq.message (lead_id, created_at DESC);

-- Voice call details
CREATE TABLE lq.call_record (
  id                bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  touchpoint_id     bigint NOT NULL UNIQUE REFERENCES lq.touchpoint(id) ON DELETE CASCADE,
  lead_id           uuid   NOT NULL REFERENCES lq.lead(id) ON DELETE CASCADE,
  provider_call_id  text,
  from_number       text,
  to_number         text,
  started_at        timestamptz,
  answered_at       timestamptz,
  ended_at          timestamptz,
  duration_sec      int,
  outcome           text CHECK (outcome IN ('answered','no_answer','busy','failed','voicemail','transferred')),
  transferred_to    uuid REFERENCES lq.staff_user(id),
  recording_url     text,
  transcript        text,
  transcript_json   jsonb,                                     -- turn-by-turn with timestamps
  cost_inr          numeric(10,4)
);
CREATE INDEX ix_call_lead ON lq.call_record (lead_id, started_at DESC);

-- ---------------------------------------------------------------------
-- 5. Qualification
-- ---------------------------------------------------------------------
CREATE TABLE lq.qualification_answer (
  id                 bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  lead_id            uuid   NOT NULL REFERENCES lq.lead(id) ON DELETE CASCADE,
  data_point_id      bigint NOT NULL REFERENCES lq.data_point(id),
  answer_option_id   bigint REFERENCES lq.answer_option(id),
  value_text         text,
  value_number       numeric,
  value_date         date,
  confidence         numeric(4,3) CHECK (confidence BETWEEN 0 AND 1),
  source             text NOT NULL CHECK (source IN
                       ('conversation','call','crm_import','crm_note','counsellor')),
  source_message_id  bigint REFERENCES lq.message(id) ON DELETE SET NULL,
  source_call_id     bigint REFERENCES lq.call_record(id) ON DELETE SET NULL,
  is_current         boolean NOT NULL DEFAULT true,            -- older answers kept for history
  captured_at        timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX ux_answer_current
  ON lq.qualification_answer (lead_id, data_point_id) WHERE is_current;
CREATE INDEX ix_answer_lead ON lq.qualification_answer (lead_id);

CREATE TABLE lq.eligibility_result (
  id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  lead_id         uuid NOT NULL REFERENCES lq.lead(id) ON DELETE CASCADE,
  programme_code  text NOT NULL REFERENCES lq.programme(code),
  status          text NOT NULL CHECK (status IN ('eligible','not_eligible','needs_review')),
  checked_by      text NOT NULL DEFAULT 'rules_engine' CHECK (checked_by IN ('rules_engine','counsellor')),
  reasons         jsonb NOT NULL DEFAULT '[]'::jsonb,
  checked_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_eligibility_lead ON lq.eligibility_result (lead_id, checked_at DESC);

-- LLM output per analysis run (Stage 5)
CREATE TABLE lq.ai_analysis (
  id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  lead_id          uuid NOT NULL REFERENCES lq.lead(id) ON DELETE CASCADE,
  conversation_id  bigint REFERENCES lq.conversation(id) ON DELETE SET NULL,
  call_id          bigint REFERENCES lq.call_record(id) ON DELETE SET NULL,
  model            text NOT NULL,
  extracted        jsonb NOT NULL,                             -- structured fields
  summary          text,
  sentiment        text CHECK (sentiment IN ('positive','neutral','negative','opt_out')),
  objections       jsonb NOT NULL DEFAULT '[]'::jsonb,
  next_best_action text,
  tokens_in        int,
  tokens_out       int,
  cost_inr         numeric(10,4),
  created_at       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_ai_analysis_lead ON lq.ai_analysis (lead_id, created_at DESC);

-- Every score ever calculated, with the config version and full breakdown
CREATE TABLE lq.score_history (
  id                 bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  lead_id            uuid   NOT NULL REFERENCES lq.lead(id) ON DELETE CASCADE,
  config_id          bigint NOT NULL REFERENCES lq.scoring_config(id),
  trigger            text   NOT NULL CHECK (trigger IN
                       ('answer','message','call','click','silence','time','disposition','config_change','manual')),
  budget_score       numeric(5,2),
  authority_score    numeric(5,2),
  need_score         numeric(5,2),
  timeline_score     numeric(5,2),
  bant_score         numeric(5,2),
  engagement_adj     numeric(5,2) NOT NULL DEFAULT 0,
  final_score        numeric(5,2),
  tier_calculated    text CHECK (tier_calculated IN ('hot','warm','nurture','cold','disqualified')),
  tier_final         text CHECK (tier_final IN ('hot','warm','nurture','cold','disqualified')),
  overrides_applied  text[] NOT NULL DEFAULT '{}',
  model_probability  numeric(5,4),                             -- predictive model output, later phase
  breakdown          jsonb  NOT NULL DEFAULT '{}'::jsonb,       -- points per parameter, reasons
  reason             text,                                     -- human-readable: "Confirmed EMI is fine"
  created_at         timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_score_history_lead ON lq.score_history (lead_id, created_at DESC);

-- ---------------------------------------------------------------------
-- 6. Counsellor workflow
-- ---------------------------------------------------------------------
CREATE TABLE lq.assignment (
  id                 bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  lead_id            uuid NOT NULL REFERENCES lq.lead(id) ON DELETE CASCADE,
  staff_id           uuid NOT NULL REFERENCES lq.staff_user(id),
  assigned_at        timestamptz NOT NULL DEFAULT now(),
  assignment_reason  text,                                     -- programme_match, language_match, load_balance, reassigned_sla
  tier_at_assignment text,
  sla_due_at         timestamptz,
  first_contact_at   timestamptz,
  status             text NOT NULL DEFAULT 'active' CHECK (status IN ('active','reassigned','completed')),
  reassigned_from    bigint REFERENCES lq.assignment(id)
);
CREATE UNIQUE INDEX ux_assignment_active ON lq.assignment (lead_id) WHERE status = 'active';
CREATE INDEX ix_assignment_staff_sla ON lq.assignment (staff_id, sla_due_at) WHERE status = 'active';

CREATE TABLE lq.disposition (
  id                  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  lead_id             uuid NOT NULL REFERENCES lq.lead(id) ON DELETE CASCADE,
  staff_id            uuid REFERENCES lq.staff_user(id),
  disposition         text NOT NULL CHECK (disposition IN (
                        'connected','no_answer','call_back_later','application_started',
                        'fee_paid','enrolled','not_interested','enrolled_elsewhere',
                        'not_eligible','wrong_number','revisit_later')),
  notes               text,
  revisit_on          date,                                    -- hands the lead back to AI nurture on this date
  score_feedback      text CHECK (score_feedback IN ('too_high','too_low','correct')),
  synced_to_crm_at    timestamptz,
  created_at          timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_disposition_lead ON lq.disposition (lead_id, created_at DESC);

CREATE TABLE lq.callback (
  id                bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  lead_id           uuid NOT NULL REFERENCES lq.lead(id) ON DELETE CASCADE,
  staff_id          uuid REFERENCES lq.staff_user(id),
  due_at            timestamptz NOT NULL,
  requested_via     text CHECK (requested_via IN ('whatsapp','voice','email','webchat','counsellor')),
  status            text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','done','missed','cancelled')),
  created_by_agent  boolean NOT NULL DEFAULT true,
  created_at        timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_callback_due ON lq.callback (staff_id, due_at) WHERE status = 'pending';

-- ---------------------------------------------------------------------
-- 7. Integration and audit
-- ---------------------------------------------------------------------
-- Every exchange with an outside system: the client CRM and the channel providers
CREATE TABLE lq.integration_sync_log (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  system      text NOT NULL CHECK (system IN ('crm','whatsapp','telephony','voice_ai','sms','email','llm')),
  lead_id     uuid REFERENCES lq.lead(id) ON DELETE SET NULL,
  direction   text NOT NULL CHECK (direction IN ('push','pull')),
  operation   text NOT NULL,                                   -- import, update_fields, disposition_pull, webhook, send ...
  payload     jsonb,
  status      text NOT NULL CHECK (status IN ('success','failed','retrying')),
  error       text,
  created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_sync_failed ON lq.integration_sync_log (system, created_at) WHERE status <> 'success';

CREATE TABLE lq.audit_log (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  actor_id    uuid REFERENCES lq.staff_user(id),
  actor_type  text NOT NULL DEFAULT 'user' CHECK (actor_type IN ('user','agent','system')),
  entity      text NOT NULL,                                   -- scoring_config, answer_option, lead ...
  entity_id   text NOT NULL,
  action      text NOT NULL,                                   -- create, update, activate, delete, export
  before      jsonb,
  after       jsonb,
  created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_audit_entity ON lq.audit_log (entity, entity_id, created_at DESC);

-- ---------------------------------------------------------------------
-- 7b. Knowledge base (answers to student questions: fees, eligibility,
--     validity, placements, admission process). Hybrid search = vector
--     similarity (pgvector) + keyword search, fused with Reciprocal Rank Fusion.
-- ---------------------------------------------------------------------
-- Embedding size: 1536 fits text-embedding-3-small (and ada-002). If you choose a
-- different embedding model, change vector(1536) here and in kb_hybrid_search().
CREATE TABLE lq.kb_document (
  id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  title           text NOT NULL,
  source_type     text NOT NULL CHECK (source_type IN ('upload','url','faq','manual')),
  file_name       text,
  source_url      text,
  programme_code  text REFERENCES lq.programme(code) ON DELETE SET NULL,  -- NULL = general
  language        text NOT NULL DEFAULT 'en',
  status          text NOT NULL DEFAULT 'processing'
                    CHECK (status IN ('processing','active','failed','archived')),
  checksum        text,                                       -- avoids re-indexing an unchanged file
  error           text,
  uploaded_by     uuid REFERENCES lq.staff_user(id),
  valid_until     date,                                       -- e.g. a fee sheet for one intake
  created_at      timestamptz NOT NULL DEFAULT now(),
  updated_at      timestamptz NOT NULL DEFAULT now()
);
CREATE TRIGGER trg_kb_document_updated BEFORE UPDATE ON lq.kb_document
  FOR EACH ROW EXECUTE FUNCTION lq.touch_updated_at();
CREATE UNIQUE INDEX ux_kb_document_checksum ON lq.kb_document (checksum) WHERE checksum IS NOT NULL;

CREATE TABLE lq.kb_chunk (
  id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  document_id      bigint NOT NULL REFERENCES lq.kb_document(id) ON DELETE CASCADE,
  chunk_no         int    NOT NULL,
  content          text   NOT NULL,
  page_no          int,
  section          text,
  token_count      int,
  embedding        vector(1536),
  embedding_model  text,                                      -- which model produced the embedding
  -- 'simple' config: no English stemming, so Hindi / Hinglish words still match
  tsv              tsvector GENERATED ALWAYS AS
                     (to_tsvector('simple', coalesce(section,'') || ' ' || content)) STORED,
  metadata         jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at       timestamptz NOT NULL DEFAULT now(),
  UNIQUE (document_id, chunk_no)
);
CREATE INDEX ix_kb_chunk_embedding ON lq.kb_chunk USING hnsw (embedding vector_cosine_ops);
CREATE INDEX ix_kb_chunk_tsv       ON lq.kb_chunk USING gin (tsv);
CREATE INDEX ix_kb_chunk_document  ON lq.kb_chunk (document_id);

-- Hybrid search used by the conversation agent.
--   SELECT * FROM lq.kb_hybrid_search(:query_embedding, 'online mba fees emi', 6, 'NVU-OMBA');
CREATE OR REPLACE FUNCTION lq.kb_hybrid_search(
  p_query_embedding vector(1536),
  p_query_text      text,
  p_match_count     int  DEFAULT 6,
  p_programme_code  text DEFAULT NULL,
  p_rrf_k           int  DEFAULT 60
) RETURNS TABLE (
  chunk_id     bigint,
  document_id  bigint,
  title        text,
  content      text,
  page_no      int,
  section      text,
  score        double precision
)
LANGUAGE sql STABLE AS $fn$
  WITH candidates AS (
    SELECT c.id, c.embedding, c.tsv
    FROM lq.kb_chunk c
    JOIN lq.kb_document d ON d.id = c.document_id
    WHERE d.status = 'active'
      AND (d.valid_until IS NULL OR d.valid_until >= current_date)
      AND (p_programme_code IS NULL OR d.programme_code IS NULL OR d.programme_code = p_programme_code)
  ),
  semantic AS (
    SELECT id, row_number() OVER (ORDER BY embedding <=> p_query_embedding) AS rnk
    FROM candidates
    WHERE embedding IS NOT NULL
    ORDER BY embedding <=> p_query_embedding
    LIMIT p_match_count * 4
  ),
  keyword AS (
    SELECT id, row_number() OVER (ORDER BY ts_rank_cd(tsv, q) DESC) AS rnk
    FROM candidates, websearch_to_tsquery('simple', p_query_text) AS q
    WHERE tsv @@ q
    ORDER BY ts_rank_cd(tsv, q) DESC
    LIMIT p_match_count * 4
  ),
  fused AS (
    SELECT id, sum(1.0 / (p_rrf_k + rnk)) AS score
    FROM (SELECT id, rnk FROM semantic UNION ALL SELECT id, rnk FROM keyword) u
    GROUP BY id
  )
  SELECT c.id, c.document_id, d.title, c.content, c.page_no, c.section, f.score::double precision
  FROM fused f
  JOIN lq.kb_chunk c    ON c.id = f.id
  JOIN lq.kb_document d ON d.id = c.document_id
  ORDER BY f.score DESC
  LIMIT p_match_count;
$fn$;

-- ---------------------------------------------------------------------
-- 8. Views
-- ---------------------------------------------------------------------

-- Counsellor queue: Hot then Warm; within a tier by score band, most recent reply,
-- nearest intake deadline. Booked callbacks are surfaced separately by due time.
CREATE OR REPLACE VIEW lq.v_counsellor_queue AS
SELECT
  l.id               AS lead_id,
  l.assigned_to,
  l.full_name,
  l.programme_code,
  l.current_tier,
  l.current_score,
  -- 100 is folded into the top band, so 95-100 is one band
  floor(LEAST(l.current_score, 99.99) / COALESCE(c.score_band_size, 5)) AS score_band,
  l.last_inbound_at,
  i.application_deadline,
  l.ai_summary,
  cb.due_at          AS callback_due_at,
  CASE l.current_tier WHEN 'hot' THEN 1 WHEN 'warm' THEN 2 ELSE 9 END AS tier_rank
FROM lq.lead l
LEFT JOIN lq.intake i ON i.id = l.target_intake_id
LEFT JOIN LATERAL (
  SELECT sc.score_band_size FROM lq.scoring_config sc
  WHERE sc.status = 'active' AND (sc.programme_code = l.programme_code OR sc.programme_code IS NULL)
  ORDER BY sc.programme_code NULLS LAST LIMIT 1
) c ON true
LEFT JOIN LATERAL (
  SELECT min(due_at) AS due_at FROM lq.callback
  WHERE lead_id = l.id AND status = 'pending'
) cb ON true
WHERE l.status IN ('qualified','with_counsellor')
  AND l.current_tier IN ('hot','warm')
  AND NOT l.do_not_contact;
-- Typical use:
--   SELECT * FROM lq.v_counsellor_queue WHERE assigned_to = $1
--   ORDER BY tier_rank, score_band DESC, last_inbound_at DESC NULLS LAST,
--            application_deadline NULLS LAST;

-- Funnel counts per campaign, for the dashboard
CREATE OR REPLACE VIEW lq.v_campaign_funnel AS
SELECT
  c.id   AS campaign_id,
  c.name AS campaign_name,
  count(*)                                                     AS leads_total,
  count(*) FILTER (WHERE l.status = 'excluded')                AS excluded,
  count(*) FILTER (WHERE l.last_outbound_at IS NOT NULL)       AS contacted,
  count(*) FILTER (WHERE l.last_inbound_at IS NOT NULL)        AS engaged,
  count(*) FILTER (WHERE l.current_tier = 'hot')               AS hot,
  count(*) FILTER (WHERE l.current_tier = 'warm')              AS warm,
  count(*) FILTER (WHERE l.current_tier = 'nurture')           AS nurture,
  count(*) FILTER (WHERE l.current_tier IN ('cold','disqualified')) AS cold_or_disqualified,
  count(*) FILTER (WHERE l.status = 'unresponsive')            AS unresponsive,
  count(*) FILTER (WHERE l.status = 'enrolled')                AS enrolled
FROM lq.campaign c
JOIN lq.lead l ON l.campaign_id = c.id
GROUP BY c.id, c.name;
