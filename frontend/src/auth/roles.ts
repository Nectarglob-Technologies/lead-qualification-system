// Who sees which screen. The API checks permissions again on every call; this only keeps
// the menu to what the person can actually use.
import type { Role } from "../api/types";

export interface MenuItem {
  path: string;
  label: string;
  roles: readonly Role[];
  section: "Leads" | "Outreach" | "Testing" | "Account" | "System";
}

const OPERATORS: readonly Role[] = ["admin", "manager"];
const EVERYONE: readonly Role[] = ["admin", "manager", "counsellor"];

export const MENU: readonly MenuItem[] = [
  { path: "/my-leads", label: "My leads", roles: EVERYONE, section: "Leads" },
  { path: "/leads", label: "All leads", roles: OPERATORS, section: "Leads" },
  { path: "/imports/new", label: "Import file", roles: OPERATORS, section: "Leads" },
  { path: "/imports", label: "Import history", roles: OPERATORS, section: "Leads" },
  { path: "/duplicates", label: "Possible duplicates", roles: OPERATORS, section: "Leads" },
  { path: "/suppression", label: "Do-not-contact list", roles: OPERATORS, section: "Leads" },
  { path: "/campaigns", label: "Campaigns", roles: OPERATORS, section: "Outreach" },
  { path: "/templates", label: "Message templates", roles: OPERATORS, section: "Outreach" },
  { path: "/reports", label: "Reports", roles: OPERATORS, section: "Outreach" },
  { path: "/console", label: "Test console", roles: OPERATORS, section: "Testing" },
  { path: "/staff", label: "Staff", roles: OPERATORS, section: "System" },
  { path: "/status", label: "System status", roles: EVERYONE, section: "System" },
  { path: "/account/password", label: "Change password", roles: EVERYONE, section: "Account" },
];

export function isRole(value: string): value is Role {
  return value === "admin" || value === "manager" || value === "counsellor";
}

export function canUse(role: string, allowed: readonly Role[]): boolean {
  return isRole(role) && allowed.includes(role);
}

export function menuFor(role: string): MenuItem[] {
  return MENU.filter((item) => canUse(role, item.roles));
}

/** Where to go after login: the first screen the role may use. */
export function homeFor(role: string): string {
  return canUse(role, OPERATORS) ? "/leads" : "/my-leads";
}

export const ROLE_LABELS: Record<Role, string> = {
  admin: "Admin",
  manager: "Manager",
  counsellor: "Counsellor",
};
export { OPERATORS, EVERYONE };
