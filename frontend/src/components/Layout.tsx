import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { NavLink, Outlet, useNavigate } from "react-router";

import { getMyLeadCounts } from "../api/endpoints";
import { isRole, menuFor, ROLE_LABELS, type MenuItem } from "../auth/roles";
import { useAuth } from "../auth/AuthContext";

/** Counsellors: a badge on "My leads" (new + unread) and a browser alert when it grows. */
function useLeadAlerts(enabled: boolean): number {
  const counts = useQuery({ queryKey: ["my-lead-counts"], queryFn: getMyLeadCounts, enabled, refetchInterval: 30_000 });
  const waiting = counts.data ? counts.data.not_contacted + counts.data.unread : 0;
  const previous = useRef<number | null>(null);
  useEffect(() => {
    if (!counts.data) return;
    if (previous.current !== null && waiting > previous.current) {
      try {
        if (typeof Notification !== "undefined" && Notification.permission === "granted") {
          new Notification("Lead Qualification", { body: "You have a new lead or a new student message.", tag: "lqa-my-leads" });
        }
      } catch {
        // notifications blocked or unsupported: the badge still shows
      }
    }
    previous.current = waiting;
  }, [counts.data, waiting]);
  useEffect(() => {
    if (!enabled) return;
    document.title = waiting > 0 ? `(${waiting}) Lead Qualification` : "Lead Qualification";
  }, [enabled, waiting]);
  return waiting;
}

const SECTIONS: MenuItem["section"][] = ["Leads", "Outreach", "Testing", "System", "Account"];

export function Layout() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const waiting = useLeadAlerts(user?.role === "counsellor");
  if (!user) return null;
  const items = menuFor(user.role);

  async function onLogout() {
    await logout();
    navigate("/login", { replace: true });
  }

  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">Lead Qualification</div>
        <nav aria-label="Main">
          {SECTIONS.map((section) => {
            const links = items.filter((item) => item.section === section);
            if (!links.length) return null;
            return (
              <div key={section} className="nav-section">
                <div className="nav-heading">{section}</div>
                {links.map((item) => (
                  <NavLink key={item.path} to={item.path} end className="nav-link">
                    {item.label}
                    {item.path === "/my-leads" && waiting > 0 && (
                      <span className="nav-badge" aria-label={`${waiting} waiting`}>
                        {waiting}
                      </span>
                    )}
                  </NavLink>
                ))}
              </div>
            );
          })}
        </nav>
        <div className="sidebar-user">
          <div className="user-name">{user.full_name}</div>
          <div className="user-role">{isRole(user.role) ? ROLE_LABELS[user.role] : user.role}</div>
          <button type="button" className="link-button" onClick={onLogout}>
            Log out
          </button>
        </div>
      </aside>
      <main className="content">
        <Outlet />
      </main>
    </div>
  );
}
