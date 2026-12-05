import type { ImportReport, LeadDetail, LeadSummary, Me, Page, TokenOut } from "../api/types";

export function me(role: string = "admin"): Me {
  return {
    id: "11111111-1111-4111-8111-111111111111",
    full_name: `Test ${role}`,
    email: `${role}@example.com`,
    role,
    languages: ["en"],
    programme_codes: [],
    is_active: true,
  };
}

export function token(role = "admin", minutes = 60): TokenOut {
  return {
    access_token: `token-${role}`,
    token_type: "bearer",
    expires_at: new Date(Date.now() + minutes * 60_000).toISOString(),
    expires_in: minutes * 60,
    user: me(role),
  };
}

export function page<T>(items: T[], total = items.length, pageNo = 1, pageSize = 50): Page<T> {
  return { items, total, page: pageNo, page_size: pageSize, pages: Math.ceil(total / pageSize) };
}

export const PRIYA_ID = "22222222-2222-4222-8222-222222222222";
export const AMIT_ID = "33333333-3333-4333-8333-333333333333";
export const AMIT2_ID = "44444444-4444-4444-8444-444444444444";

export function lead(overrides: Partial<LeadSummary> = {}): LeadSummary {
  return {
    id: PRIYA_ID,
    crm_lead_id: "CRM1001",
    full_name: "Priya Sharma",
    phone_e164: "+919820145678",
    email: "priya.sharma@gmail.com",
    city: "Mumbai",
    lead_source: "Website brochure",
    enquiry_date: "2026-09-20",
    course_enquired: "Online MBA - HR",
    programme_code: "NVU-OMBA",
    status: "ready",
    exclusion_reason: null,
    merged_into_lead_id: null,
    outreach_priority: 100,
    created_at: "2026-11-21T05:00:00Z",
    ...overrides,
  };
}

export function leadDetail(overrides: Partial<LeadDetail> = {}): LeadDetail {
  return {
    ...lead(),
    first_name: "Priya",
    alt_phone_e164: null,
    state: null,
    preferred_language: null,
    source_campaign: null,
    do_not_contact: false,
    next_action_at: null,
    outreach_priority_breakdown: {
      total: 100,
      recency: { points: 40, detail: "62 days ago" },
      source: { points: 25, group: "high", detail: "Website brochure" },
      disposition: { points: 25, group: "callback", latest: "call_back_later" },
      notes: { points: 10, detail: ["comparing: NMIMS"] },
      segment: "Online MBA · 0-3 months · high",
      first_channel: "whatsapp",
      skip_calls: false,
      opening: "send a comparison with the institutes they named",
      contact_after: null,
      computed_on: "2026-11-21",
      course_match: { text: "online mba - hr", programme_code: "NVU-OMBA", method: "alias", confidence: 0.9 },
      prefilled: [],
    },
    contact_check: {
      phone_valid: true,
      phone_line_type: "mobile",
      phone_active: null,
      whatsapp_available: null,
      email_valid: true,
      dnd_registered: null,
      checked_at: "2026-11-21T05:00:00Z",
      details: { possible_duplicates: [] },
    },
    consents: [],
    source_records: [],
    crm_history: [],
    known_answers: [],
    ...overrides,
  };
}

export function report(overrides: Partial<ImportReport> = {}): ImportReport {
  return {
    batch_id: 7,
    kind: "leads",
    dry_run: true,
    file_name: "sample_leads.csv",
    total_rows: 54,
    imported: 0,
    created: 0,
    updated: 0,
    rejected: 1,
    with_warnings: 3,
    mapping: { "Lead ID": "crm_lead_id", "Mobile No.": "phone", Remarks: "notes", Colour: null },
    mapping_problems: [],
    unmapped_columns: ["Colour"],
    file_warnings: [],
    already_imported_batch: null,
    rows: [
      { line: 12, outcome: "rejected", crm_lead_id: "CRM1011", reason: "no phone and no email", warnings: [] },
      { line: 5, outcome: "ok", crm_lead_id: "CRM1004", warnings: ["email: possible typo in 'gmial.com'"] },
    ],
    preview: [{ crm_lead_id: "CRM1001", phone: "+919820145678", notes: null }],
    processing: {},
    ...overrides,
  };
}
