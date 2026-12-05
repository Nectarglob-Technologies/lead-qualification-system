// How values are shown: Indian date order, India time, readable labels for codes.
const IST = "Asia/Kolkata";

const dateFormat = new Intl.DateTimeFormat("en-IN", {
  day: "2-digit",
  month: "short",
  year: "numeric",
  timeZone: "UTC", // plain dates (2026-09-20) have no time: never shift them
});
const dateTimeFormat = new Intl.DateTimeFormat("en-IN", {
  day: "2-digit",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
  timeZone: IST,
});

export const DASH = "—";

/** "2026-09-20" -> "20 Sept 2026". Empty or invalid -> "—". */
export function formatDate(value: string | null | undefined): string {
  if (!value) return DASH;
  const day = /^\d{4}-\d{2}-\d{2}$/.test(value) ? `${value}T00:00:00Z` : value;
  const time = Date.parse(day);
  return Number.isNaN(time) ? value : dateFormat.format(time);
}

/** An API timestamp in India time: "21 Nov 2026, 17:24". */
export function formatDateTime(value: string | null | undefined): string {
  if (!value) return DASH;
  const time = Date.parse(value);
  return Number.isNaN(time) ? value : dateTimeFormat.format(time);
}

const WORDS: Record<string, string> = { crm: "CRM", whatsapp: "WhatsApp", sms: "SMS", dnd: "DND", ai: "AI", id: "ID" };

/** "active_with_counsellor" -> "Active with counsellor"; "crm_note" -> "CRM note". */
export function humanize(code: string | null | undefined): string {
  if (!code) return DASH;
  const words = code.replace(/[_-]+/g, " ").trim().split(/\s+/);
  const text = words.map((word) => WORDS[word.toLowerCase()] ?? word).join(" ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** "+919820145678" -> "+91 98201 45678" (other numbers unchanged). */
export function formatPhone(value: string | null | undefined): string {
  if (!value) return DASH;
  const match = /^\+91(\d{5})(\d{5})$/.exec(value);
  return match ? `+91 ${match[1]} ${match[2]}` : value;
}

export function formatNumber(value: number | null | undefined): string {
  if (value === null || value === undefined) return DASH;
  return new Intl.NumberFormat("en-IN").format(value);
}

/** 100000 -> "₹1,00,000". */
export function formatInr(value: number | null | undefined): string {
  if (value === null || value === undefined) return DASH;
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 0,
  }).format(value);
}

export function yesNo(value: boolean | null | undefined): string {
  if (value === null || value === undefined) return "Unknown";
  return value ? "Yes" : "No";
}

export function plural(count: number, word: string, many = `${word}s`): string {
  return `${formatNumber(count)} ${count === 1 ? word : many}`;
}

export const EXCLUSION_LABELS: Record<string, string> = {
  duplicate: "Duplicate (merged)",
  opted_out: "Opted out / DND",
  enrolled: "Already enrolled",
  joined_elsewhere: "Joined another institute",
  not_interested: "Not interested (recently)",
  wrong_number: "Wrong number",
  active_with_counsellor: "Active with a counsellor",
  no_valid_contact: "No valid phone or email",
};

export function exclusionLabel(code: string | null | undefined): string {
  if (!code) return DASH;
  return EXCLUSION_LABELS[code] ?? humanize(code);
}
