// Shapes of the API responses used by the screens (mirrors backend/app/api/schemas).
// src/api/contract.ts checks them against the types generated from the backend, so a
// backend change that breaks a screen fails `npm run typecheck`.
// Fields the backend gives a default are optional (`?`); dates are ISO strings.

export type Role = "admin" | "manager" | "counsellor";

export type JsonObject = Record<string, unknown>;

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
}

export interface ErrorBody {
  code: string;
  message: string;
  details?: unknown;
  request_id?: string | null;
}

// --- auth -----------------------------------------------------------------------------
export interface Me {
  id: string;
  full_name: string;
  email: string;
  role: string;
  languages: string[];
  programme_codes: string[];
  is_active: boolean;
  is_available?: boolean;
}

export interface TokenOut {
  access_token: string;
  token_type?: string;
  expires_at: string;
  expires_in: number;
  user: Me;
}

// --- health and AI ----------------------------------------------------------------------
export interface ComponentStatus {
  ok: boolean;
  latency_ms: number;
  error?: string | null;
}

export interface Health {
  status: "ok" | "unavailable";
  checks: Record<string, ComponentStatus>;
  app: string;
  version: string;
  environment: string;
  migration_version: string | null;
}

export interface AIStatus {
  provider: string;
  endpoint_host: string | null;
  api_key_set: boolean;
  chat_api: string;
  chat_deployment: string | null;
  embed_deployment: string | null;
  problems: string[];
  // plain decimals: the API sends them as text, e.g. "500.00"
  daily_budget_inr: string | number | null;
  spent_today_inr?: string | number | null;
}

// --- programmes (filter list) -----------------------------------------------------------
export interface ProgrammeSummary {
  code: string;
  name: string;
  university: string | null;
}

// --- imports ----------------------------------------------------------------------------
export type ImportKind = "leads" | "crm_history";

export interface ImportRow {
  line: number;
  outcome: string;
  crm_lead_id?: string | null;
  lead_id?: string | null;
  warnings?: string[];
  reason?: string | null;
}

export interface ImportReport {
  batch_id: number | null;
  kind: string;
  dry_run: boolean;
  file_name: string;
  total_rows: number;
  imported: number;
  created: number;
  updated: number;
  rejected: number;
  with_warnings: number;
  mapping: Record<string, string | null>;
  mapping_problems: string[];
  unmapped_columns: string[];
  file_warnings: string[];
  already_imported_batch: number | null;
  rows: ImportRow[];
  preview: JsonObject[];
  processing: JsonObject;
}

export interface ImportBatchSummary {
  id: number;
  kind: string;
  file_name: string;
  status: string;
  total_rows: number;
  imported_rows: number;
  rejected_rows: number;
  uploaded_by: string | null;
  created_at: string;
}

export interface ImportBatch extends ImportBatchSummary {
  column_map: JsonObject;
  report: JsonObject;
}

// --- leads ------------------------------------------------------------------------------
export interface LeadSummary {
  id: string;
  crm_lead_id: string | null;
  full_name: string | null;
  phone_e164: string | null;
  email: string | null;
  city: string | null;
  lead_source: string | null;
  enquiry_date: string | null;
  course_enquired: string | null;
  programme_code: string | null;
  status: string;
  exclusion_reason: string | null;
  merged_into_lead_id: string | null;
  outreach_priority: number | null;
  /** Step 20: the newest score (0-100) and tier (hot, warm, nurture, cold, disqualified). */
  current_score?: number | null;
  current_tier?: string | null;
  created_at: string;
}

export interface ContactCheck {
  phone_valid: boolean | null;
  phone_line_type: string | null;
  phone_active: boolean | null;
  whatsapp_available: boolean | null;
  email_valid: boolean | null;
  dnd_registered: boolean | null;
  checked_at: string;
  details: JsonObject | null;
}

export interface Consent {
  id: number;
  channel: string;
  purpose: string;
  status: string;
  source: string;
  evidence: JsonObject | null;
  recorded_at: string;
}

export interface SourceRecord {
  id: number;
  crm_lead_id: string | null;
  lead_source: string | null;
  source_campaign: string | null;
  enquiry_date: string | null;
  course_enquired: string | null;
  import_batch_id: number | null;
  imported_at: string;
}

export interface CrmHistoryEntry {
  id: number;
  occurred_at: string | null;
  disposition: string | null;
  counsellor_name: string | null;
  notes: string | null;
  extracted: JsonObject | null;
  import_batch_id: number | null;
}

export interface KnownAnswer {
  data_point: string;
  answer: string | null;
  value_text: string | null;
  value_number: number | null;
  confidence: number | null;
  source: string;
}

export interface LeadDetail extends LeadSummary {
  first_name: string | null;
  alt_phone_e164: string | null;
  state: string | null;
  preferred_language: string | null;
  source_campaign: string | null;
  do_not_contact: boolean;
  next_action_at: string | null;
  outreach_priority_breakdown: JsonObject | null;
  contact_check: ContactCheck | null;
  consents: Consent[];
  source_records: SourceRecord[];
  crm_history: CrmHistoryEntry[];
  known_answers?: KnownAnswer[];
  /** Why the lead's phone or email is on the do-not-contact list. */
  suppression_reasons?: string[];
  /** The student sent START but an admin must lift the opt-out. */
  start_requested?: boolean;
}

export interface CommunicationMessage {
  id: number;
  direction: string;
  sender: string;
  content_type: string;
  content: string | null;
  language: string | null;
  created_at: string;
  delivery_status: string | null;
  sent_at: string | null;
  delivered_at: string | null;
  read_at: string | null;
  failed_at: string | null;
  delivery_error: string | null;
}

export interface CommunicationConversation {
  id: number;
  channel: string;
  status: string;
  started_at: string;
  last_message_at: string | null;
  service_window_ends_at: string | null;
  messages: CommunicationMessage[];
}

/** An email template that can be used for an invitation (approved and active). */
export interface EmailTemplateOption {
  id: number;
  code: string;
  language: string;
  subject: string | null;
  approval_status: string;
  is_active: boolean;
}

/** Email Phase A: the queued invitation (the email worker sends it). */
export interface EmailInvitation {
  touchpoint_id: number;
  conversation_id: number;
  status: string;
  subject: string;
  to: string;
  ref: string;
}

export interface LeadCommunications {
  lead_id: string;
  conversations: CommunicationConversation[];
}

export interface ProcessOut {
  leads: number;
  counts: Record<string, number>;
  ai_notes_read: number;
  ai_errors: number;
  outcomes: Record<string, JsonObject>;
}

export interface PossibleDuplicate {
  lead: LeadSummary;
  similar: LeadSummary[];
}

export type ConsentChannel = "voice" | "whatsapp" | "sms" | "email" | "all";

export interface ConsentIn {
  channel: ConsentChannel;
  status: "granted" | "withdrawn";
  source?: string;
  note?: string | null;
}

export type LiftOptOutChannels = "whatsapp" | "email" | "all";

export interface LiftOptOutIn {
  channels: LiftOptOutChannels;
  note: string;
}

export interface LiftOptOutResult {
  granted: string[];
  suppression_removed: number;
  reopened: boolean;
  lead: LeadDetail;
}

// --- suppression list -------------------------------------------------------------------
export type SuppressionReason = "opted_out" | "complaint" | "wrong_number" | "legal";

export interface SuppressionEntry {
  id: number;
  phone_e164: string | null;
  email: string | null;
  reason: string;
  created_at: string;
}

export interface SuppressionIn {
  phone?: string | null;
  email?: string | null;
  reason?: SuppressionReason;
}

// --- test console (Step 18) ---------------------------------------------------------------
export interface KnowledgeSource {
  chunk_id: number;
  document_id: number;
  title: string;
  section?: string | null;
  page?: number | null;
}

export interface UnderstoodAnswer {
  data_point: string;
  option: string | null;
  number: number | null;
  text: string | null;
  confidence: number;
  how: string;
}

/** What the agent read from one student message (message.payload.understood). */
export interface Understood {
  signal?: string | null;
  stage?: string;
  language?: string;
  asking?: string | null;
  answers?: UnderstoodAnswer[];
  ai?: string;
  intent?: string | null;
  eligibility?: string | null;
  qualified?: boolean;
  ai_calls?: number;
  objection?: string;
  knowledge?: { status: string; sources: KnowledgeSource[]; reason: string | null };
  actions?: Array<{ kind: string } & JsonObject>;
}

export interface ChatMessage {
  id: number;
  direction: string;
  sender: string;
  content_type: string;
  content: string | null;
  quick_replies?: string[];
  sources?: JsonObject[];
  language: string | null;
  created_at: string;
  understood?: JsonObject | null;
}

export interface ConversationLead {
  id: string;
  full_name: string | null;
  status: string;
  close_reason: string | null;
  programme_code: string | null;
  do_not_contact: boolean;
}

export interface Conversation {
  id: number;
  lead: ConversationLead;
  channel: string;
  status: string;
  started_at: string;
  last_message_at: string | null;
  state: JsonObject;
  messages: ChatMessage[];
}

export interface ConsoleLead {
  id: string;
  crm_lead_id: string | null;
  full_name: string | null;
  programme_code: string | null;
  preferred_language: string | null;
  status: string;
  close_reason: string | null;
  exclusion_reason: string | null;
  created_at: string;
  current_score?: number | null;
  current_tier?: string | null;
  archived?: boolean;
  stage?: string | null;
  conversation_id?: number | null;
  conversation_status?: string | null;
}

export interface ConsoleAnswer {
  data_point: string;
  label: string;
  dimension: string;
  required: boolean;
  option: string | null;
  value: string | null;
  value_text: string | null;
  value_number: number | null;
  source: string;
  confirmed: boolean;
  confidence: number | null;
  message_id: number | null;
  captured_at: string;
}

export interface ConsoleEligibility {
  programme_code: string;
  programme_name: string | null;
  is_lead_programme: boolean;
  status: string;
  checked_by: string;
  reasons: unknown[];
  checked_at: string;
}

export interface ConsoleObjection {
  kind: string | null;
  phrase: string | null;
  detected_by: string | null;
  repeated: boolean;
  message_id: number | null;
  at: string;
}

/** Step 19: what a counsellor should know after a conversation. */
export interface ConversationAnalysis {
  id: number;
  conversation_id: number | null;
  created_at: string;
  method: string;
  trigger: string;
  ai?: string | null;
  model: string;
  prompt?: string | null;
  summary: string | null;
  sentiment: string | null;
  objections: Array<{ kind: string; resolved: boolean; note?: string | null; by?: string | null }>;
  next_best_action: string | null;
  next_best_action_label?: string | null;
  key_facts?: string[];
  answers_saved?: JsonObject[];
  dropped?: string[];
  cost_inr?: number | null;
}

export interface ConsoleView {
  lead: ConsoleLead;
  conversation: Conversation | null;
  state: JsonObject;
  handover: JsonObject | null;
  answers: ConsoleAnswer[];
  missing_required: Array<{ data_point: string; label: string }>;
  eligibility: ConsoleEligibility[];
  objections: ConsoleObjection[];
  consents: Array<{ channel: string; status: string; source: string; at: string }>;
  start: JsonObject;
  ai: { provider: string; ai_on: boolean; kb_answers: boolean; note: string };
  analysis: ConversationAnalysis | null;
  analyses: number;
  /** Step 20: score history, newest first. */
  scores?: LeadScore[];
}

/** Step 20: one line of a score breakdown (an answer and its points). */
export interface ScoreItem {
  data_point: string;
  label: string;
  answer: string | null;
  option: string | null;
  points: number;
  max_points: number;
}

export interface ScoreBreakdown {
  version?: string;
  weights?: Record<string, number>;
  dimensions?: Record<string, { score: number; earned: number; max: number; items: ScoreItem[] }>;
  bant?: number;
  engagement?: number;
  engagement_rules?: Array<{ code: string; description: string; points: number }>;
  final?: number;
  tier_calculated?: string;
  tier_final?: string;
  overrides?: Array<{ code: string; description: string; effect: string; tier: string | null; from: string; to: string; changed: boolean }>;
  disqualified?: string[];
  facts?: JsonObject;
}

/** Step 20: one row of a lead's score history. */
export interface LeadScore {
  id: number;
  lead_id: string;
  config_id: number;
  version_label?: string | null;
  trigger: string;
  budget_score: number | null;
  authority_score: number | null;
  need_score: number | null;
  timeline_score: number | null;
  bant_score: number | null;
  engagement_adj: number;
  final_score: number | null;
  tier_calculated: string | null;
  tier_final: string | null;
  overrides_applied: string[];
  /** The full calculation; read it with breakdownOf() (lib/scores.ts). */
  breakdown: JsonObject;
  reason: string | null;
  created_at: string;
}

export interface ConsoleTurn {
  replies: ChatMessage[];
  detail: JsonObject;
  view: ConsoleView;
}

export interface ConsoleLeadIn {
  template_lead_id?: string | null;
  full_name?: string | null;
  programme_code?: string | null;
  preferred_language?: "en" | "hi" | null;
  copy_answers: boolean;
}

export interface StudentMessageIn {
  text?: string | null;
  quick_reply?: string | null;
}

export interface KbHit {
  rank: number;
  score: number;
  chunk_id: number;
  document_id: number;
  title: string;
  section: string | null;
  page_no: number | null;
  content: string;
  programme_code: string | null;
  language: string | null;
  valid_until: string | null;
}

export interface KbSearchOut {
  query: string;
  words: string;
  mode: string;
  embedding_model: string;
  programme_code: string | null;
  warnings?: string[];
  results: KbHit[];
}

/** Step 21: one background job's schedule and last run. */
export interface JobStatus {
  name: string;
  description: string;
  schedule: string;
  last_started?: string | null;
  last_finished?: string | null;
  running?: boolean;
  ok?: boolean | null;
  summary?: JsonObject | null;
  error?: string | null;
  duration_ms?: number | null;
  runs?: number;
  failures?: number;
  skipped?: number;
}

export interface JobsStatus {
  redis_ok: boolean;
  problem?: string | null;
  jobs: JobStatus[];
}

/** Step 22: campaigns. */
export interface Campaign {
  id: number;
  name: string;
  description: string | null;
  cadence_id: number;
  segment_filter: JsonObject;
  is_pilot: boolean;
  control_group_pct: number;
  daily_lead_limit: number | null;
  status: string;
  starts_at: string | null;
  ends_at: string | null;
  created_at: string;
}

export interface CadenceStepSummary {
  step_no: number;
  day_offset: number;
  channel: string;
  template_code: string;
}

export interface CadenceOption {
  id: number;
  name: string;
  is_default: boolean;
  is_active: boolean;
  steps: CadenceStepSummary[];
}

export interface CampaignIn {
  name: string;
  cadence_id: number | null;
  segment_filter: JsonObject;
  is_pilot: boolean;
  control_group_pct: number;
  daily_lead_limit: number | null;
}

export interface CampaignStats {
  enrolled: number;
  control_group: number;
  active: number;
  completed: number;
  stopped: number;
  replied: number;
  stop_reasons: Record<string, number>;
  messages: Record<string, number>;
  tiers: Record<string, number>;
}

export interface Enrollment {
  id: number;
  lead_id: string;
  lead_name: string | null;
  lead_tier: string | null;
  current_step: number;
  status: string;
  stop_reason: string | null;
  enrolled_at: string;
  next_step_at: string | null;
  completed_at: string | null;
}

export interface CampaignDetail {
  campaign: Campaign;
  stats: CampaignStats;
  launch_problems: string[];
  enrollments: Enrollment[];
}

/** Part 3: counsellor work. */
export interface MyLead {
  assignment_id: number;
  lead_id: string;
  full_name: string | null;
  phone: string | null;
  email: string | null;
  programme_code: string | null;
  course_enquired: string | null;
  tier: string | null;
  score: number | null;
  status: string;
  counsellor: string;
  assigned_at: string;
  reason: string | null;
  sla_due_at: string | null;
  first_contact_at: string | null;
  overdue: boolean;
  next_callback_at: string | null;
  summary: string | null;
  unread?: number;
}

export interface MyLeadDetail {
  lead_id: string;
  full_name: string | null;
  phone: string | null;
  email: string | null;
  city: string | null;
  programme_code: string | null;
  course_enquired: string | null;
  status: string;
  tier: string | null;
  score: number | null;
  score_reason: string | null;
  summary: string | null;
  next_best_action: string | null;
  assigned_to: string | null;
  sla_due_at: string | null;
  answers: { data_point: string; label: string; answer: string | null; source: string; captured_at: string | null }[];
  messages: { id: number; channel: string; direction: string; sender: string; content: string | null; created_at: string }[];
  outcomes: { id: number; disposition: string; notes: string | null; revisit_on: string | null; staff_name: string | null; created_at: string }[];
  callbacks: { id: number; due_at: string; status: string; requested_via: string | null }[];
  chat: ChatInfo;
}

export interface ChatInfo {
  conversation_id: number | null; mode: "ai" | "counsellor" | "none" | string; taken_by: string | null;
  window_open: boolean; window_ends_at: string | null; handover_reason: string | null;
  handover_label: string | null; handover_note: string | null; unread: number;
}
export interface ReplyResult { message_id: number; touchpoint_id: number | null; chat: ChatInfo }
export interface LeadCounts { open: number; not_contacted: number; overdue: number; unread: number }

export interface OutcomeIn {
  disposition: string;
  notes: string | null;
  revisit_on: string | null;
  callback_at: string | null;
  score_feedback: string | null;
}

export interface OutcomeResult {
  id: number;
  disposition: string;
  lead_status: string;
  assignment_open: boolean;
}

export interface Counsellor {
  id: string;
  full_name: string;
  languages: string[];
  programme_codes: string[];
  max_open_leads: number;
  open_leads: number;
  is_available: boolean;
}

export interface StaffMember {
  id: string; full_name: string; email: string; phone_e164: string | null; role: string;
  languages: string[]; programme_codes: string[]; max_open_leads: number; crm_user_id: string | null;
  is_available: boolean; is_active: boolean; created_at: string; updated_at: string;
  open_leads: number; free_capacity: number;
}
export interface StaffIn {
  full_name: string; email: string; password?: string; role: string; phone_e164: string | null;
  languages: string[]; programme_codes: string[]; max_open_leads: number; is_available?: boolean;
}
export interface MessageTemplate {
  id: number; code: string; channel: string; language: string; subject: string | null; body: string;
  variables: string[]; provider_template_name: string | null; dlt_template_id: string | null;
  approval_status: string; is_active: boolean; created_at: string;
}
export interface TemplateIn {
  code?: string; channel?: string; language?: string; subject?: string | null; body?: string; is_active?: boolean;
}
export interface FunnelCounts {
  arrived: number; contacted: number; replied: number; qualified: number; with_counsellor: number; enrolled: number;
}
export interface ReportSummary {
  since: string; until: string; funnel: FunnelCounts; by_source: (FunnelCounts & { source: string })[];
  by_tier: Record<string, number>;
  counsellors: { counsellor: string | null; assigned: number; contacted: number; on_time: number;
    enrolled: number; median_minutes_to_contact: number | null; open_now: number }[];
  campaigns: { campaign_id: number; name: string; status: string; enrolled: number; active: number;
    replied: number; opted_out: number; completed: number }[];
  outcomes: Record<string, number>;
}
export interface Problem { key: string; level: "error" | "warn" | string; text: string }
