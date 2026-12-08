// Every API call the screens make, with its types. Paths are relative to /api/v1.
import { api, type QueryValue } from "./client";
import type {
  AIStatus,
  ConsentIn,
  LiftOptOutIn,
  LiftOptOutResult,
  ConsoleLead,
  ConsoleLeadIn,
  ConsoleTurn,
  Campaign,
  CampaignDetail,
  CampaignIn,
  CadenceOption,
  ConsoleView,
  Counsellor,
  MyLead,
  MyLeadDetail,
  OutcomeIn,
  OutcomeResult,
  EmailInvitation,
  EmailTemplateOption,
  JobsStatus,
  Health,
  ImportBatch,
  ImportBatchSummary,
  ImportKind,
  ImportReport,
  KbSearchOut,
  LeadDetail,
  LeadCommunications,
  LeadSummary,
  Me,
  Page,
  PossibleDuplicate,
  ProcessOut,
  ProgrammeSummary,
  StudentMessageIn,
  SuppressionEntry,
  SuppressionIn,
  TokenOut,
  StaffIn,
  StaffMember,
  MessageTemplate,
  TemplateIn,
  ReportSummary,
  Problem,
  ChatInfo,
  LeadCounts,
  ReplyResult,
} from "./types";

// --- auth -----------------------------------------------------------------------------
export const login = (email: string, password: string) =>
  api<TokenOut>("/auth/login", { json: { email, password }, noAuthRedirect: true });

export const getMe = () => api<Me>("/auth/me");

export const changePassword = (current_password: string, new_password: string) =>
  api<TokenOut>("/auth/change-password", { json: { current_password, new_password } });

export const logout = () => api<void>("/auth/logout", { method: "POST", noAuthRedirect: true });

// --- health and AI ----------------------------------------------------------------------
/** /health answers 503 with the same body when a dependency is down: return it either way. */
export async function getHealth(): Promise<Health> {
  const response = await fetch("/health", { headers: { Accept: "application/json" } });
  if (response.status !== 200 && response.status !== 503) {
    throw new Error(`Health check failed (HTTP ${response.status}).`);
  }
  return (await response.json()) as Health;
}

export const getAiStatus = () => api<AIStatus>("/ai/status");

export const getJobs = () => api<JobsStatus>("/system/jobs");
export const getMyLeadCounts = () => api<LeadCounts>("/my-leads/counts");
export const markLeadSeen = (leadId: string) => api<void>(`/my-leads/${leadId}/seen`, { method: "POST" });
export const takeOverChat = (leadId: string) => api<ChatInfo>(`/leads/${leadId}/chat/take-over`, { method: "POST" });
export const handBackChat = (leadId: string) => api<ChatInfo>(`/leads/${leadId}/chat/hand-back`, { method: "POST" });
export const replyToStudent = (leadId: string, text: string) =>
  api<ReplyResult>(`/leads/${leadId}/chat/reply`, { json: { text } });

// --- counsellor work (Part 3) -------------------------------------------------------------
export const listMyLeads = (staffId?: string) =>
  api<MyLead[]>("/my-leads", { query: staffId ? { staff_id: staffId } : {} });
export const getMyLead = (leadId: string) => api<MyLeadDetail>(`/my-leads/${leadId}`);
export const recordOutcome = (leadId: string, body: OutcomeIn) =>
  api<OutcomeResult>(`/leads/${leadId}/outcomes`, { json: body });
export const assignLead = (leadId: string, staffId: string) =>
  api<{ id: number }>(`/leads/${leadId}/assign`, { json: { staff_id: staffId } });
export const listCounsellors = () => api<Counsellor[]>("/counsellors");
export const setMyAvailability = (isAvailable: boolean) =>
  api<{ is_available: boolean }>("/staff/me/availability", { method: "PUT", json: { is_available: isAvailable } });

// --- campaigns (Step 22) -----------------------------------------------------------------
export const listCampaigns = () => api<Page<Campaign>>("/campaigns", { query: { page_size: 100 } });
export const listCadences = () => api<CadenceOption[]>("/cadences");
export const createCampaign = (body: CampaignIn) => api<Campaign>("/campaigns", { json: body });
export const getCampaignDetail = (id: number) => api<CampaignDetail>(`/campaigns/${id}/detail`);
export const changeCampaign = (id: number, action: "launch" | "pause" | "resume") =>
  api<CampaignDetail>(`/campaigns/${id}/${action}`, { method: "POST" });

// --- programmes -------------------------------------------------------------------------
export const listProgrammes = () =>
  api<Page<ProgrammeSummary>>("/programmes", { query: { active: true, page_size: 100 } });

// --- imports ----------------------------------------------------------------------------
export const getImportFields = () => api<Record<string, string>>("/imports/fields");

export interface ImportRequest {
  kind: ImportKind;
  file: File;
  mapping?: Record<string, string | null> | null;
  dryRun: boolean;
  process?: boolean;
  sheet?: string | null;
}

export function importFile(request: ImportRequest): Promise<ImportReport> {
  const form = new FormData();
  form.append("file", request.file, request.file.name);
  if (request.mapping) form.append("mapping", JSON.stringify(request.mapping));
  const path = request.kind === "leads" ? "/imports/leads" : "/imports/crm-history";
  return api<ImportReport>(path, {
    method: "POST",
    form,
    query: { dry_run: request.dryRun, process: request.process ?? true, sheet: request.sheet },
  });
}

export const listImports = (page: number, kind?: ImportKind | "") =>
  api<Page<ImportBatchSummary>>("/imports", { query: { page, page_size: 25, kind } });

export const getImport = (id: number) => api<ImportBatch>(`/imports/${id}`);

// --- leads ------------------------------------------------------------------------------
export interface LeadQuery {
  page?: number;
  page_size?: number;
  status?: string;
  exclusion_reason?: string;
  programme?: string;
  min_priority?: number;
  batch_id?: number;
  include_merged?: boolean;
  q?: string;
}

export const listLeads = (query: LeadQuery) =>
  api<Page<LeadSummary>>("/leads", { query: query as Record<string, QueryValue> });

export const getLead = (id: string) => api<LeadDetail>(`/leads/${id}`);
export const getLeadCommunications = (id: string) => api<LeadCommunications>(`/leads/${id}/communications`);

export const processLeads = (leadIds: string[] | null, useAi = true) =>
  api<ProcessOut>("/leads/process", { json: { lead_ids: leadIds, use_ai: useAi } });

export const possibleDuplicates = () => api<PossibleDuplicate[]>("/leads/possible-duplicates");

/** Merge `leadId` (the duplicate) into `intoLeadId` (the lead that is kept). */
export const mergeLead = (leadId: string, intoLeadId: string) =>
  api<LeadSummary>(`/leads/${leadId}/merge`, { json: { into_lead_id: intoLeadId } });

export const markNotDuplicate = (leadId: string, otherLeadId: string) =>
  api<LeadSummary>(`/leads/${leadId}/not-duplicate`, { json: { other_lead_id: otherLeadId } });

// --- email (Phase A) -------------------------------------------------------------------
export const listEmailTemplates = () =>
  api<Page<EmailTemplateOption>>("/templates", {
    query: { channel: "email", approval_status: "approved", active: true, page_size: 100 },
  });

export const sendEmailInvitation = (leadId: string, templateCode: string) =>
  api<EmailInvitation>(`/leads/${leadId}/email-invitation`, { json: { template_code: templateCode } });

export const addConsent = (leadId: string, consent: ConsentIn) =>
  api<LeadDetail>(`/leads/${leadId}/consent`, { json: consent });

export const liftOptOut = (leadId: string, body: LiftOptOutIn) =>
  api<LiftOptOutResult>(`/leads/${leadId}/lift-opt-out`, { json: body });

// --- suppression list -------------------------------------------------------------------
export const listSuppression = (page: number, q?: string) =>
  api<Page<SuppressionEntry>>("/suppression", { query: { page, page_size: 50, q } });

export const addSuppression = (entry: SuppressionIn) =>
  api<SuppressionEntry>("/suppression", { json: entry });

export const deleteSuppression = (id: number) =>
  api<void>(`/suppression/${id}`, { method: "DELETE" });

// --- test console (Step 18): test copies of leads only ------------------------------------
export const listTestLeads = (includeArchived = true) =>
  api<ConsoleLead[]>("/console/test-leads", { query: { include_archived: includeArchived } });

export const createTestLead = (body: ConsoleLeadIn) =>
  api<ConsoleView>("/console/test-leads", { method: "POST", json: body });

export const getTestLead = (id: string) => api<ConsoleView>(`/console/test-leads/${id}`);

export const sendConsoleMessage = (id: string, message: StudentMessageIn) =>
  api<ConsoleTurn>(`/console/test-leads/${id}/messages`, { method: "POST", json: message });

export const analyseTestLead = (id: string) =>
  api<ConsoleView>(`/console/test-leads/${id}/analyse`, { method: "POST" });

export const scoreTestLead = (id: string) =>
  api<ConsoleView>(`/console/test-leads/${id}/score`, { method: "POST" });

export const resetTestLead = (id: string) =>
  api<ConsoleView>(`/console/test-leads/${id}/reset`, { method: "POST" });

// --- knowledge base ---------------------------------------------------------------------
export const searchKnowledge = (query: string, programmeCode: string | null) =>
  api<KbSearchOut>("/knowledge/search", {
    method: "POST",
    json: { query, programme_code: programmeCode, limit: 4 },
  });

// --- staff and message templates (Part 4) -----------------------------------------------
export const listStaff = (page: number, q?: string, role?: string) =>
  api<Page<StaffMember>>("/staff", { query: { page, page_size: 50, q: q || undefined, role: role || undefined } });
export const createStaff = (body: StaffIn) => api<StaffMember>("/staff", { json: body });
export const updateStaff = (id: string, body: Partial<StaffIn>) =>
  api<StaffMember>(`/staff/${id}`, { method: "PATCH", json: body });
export const deactivateStaff = (id: string) =>
  api<{ staff: StaffMember; leads_to_reassign: number }>(`/staff/${id}/deactivate`, { method: "POST" });
export const activateStaff = (id: string) => api<StaffMember>(`/staff/${id}/activate`, { method: "POST" });
export const resetStaffPassword = (id: string, newPassword: string) =>
  api<void>(`/staff/${id}/reset-password`, { json: { new_password: newPassword } });
export const setStaffAvailability = (id: string, isAvailable: boolean) =>
  api<StaffMember>(`/staff/${id}/availability`, { method: "PUT", json: { is_available: isAvailable } });
export const listTemplates = (channel?: string) =>
  api<Page<MessageTemplate>>("/templates", { query: { page_size: 100, channel: channel || undefined } });
export const createTemplate = (body: TemplateIn & { provider_template_name?: string | null }) =>
  api<MessageTemplate>("/templates", { json: body });
export const updateTemplate = (id: number, body: TemplateIn) =>
  api<MessageTemplate>(`/templates/${id}`, { method: "PATCH", json: body });
export const changeTemplateApproval = (id: number, action: "submit" | "approve" | "reject", body: { provider_template_name?: string; note?: string } = {}) =>
  api<MessageTemplate>(`/templates/${id}/${action}`, { json: body });

// --- reports, privacy, monitoring (Part 4) -----------------------------------------------
export const getReport = (days: number) => api<ReportSummary>("/reports/summary", { query: { days } });
export const getProblems = () => api<Problem[]>("/system/problems");
export const exportLeadData = (leadId: string) => api<Record<string, unknown>>(`/leads/${leadId}/export`);
export const eraseLead = (leadId: string, confirmName: string, reason: string) =>
  api<Record<string, unknown>>(`/leads/${leadId}/erase`, { json: { confirm_name: confirmName, reason } });
