// Staff (Part 4): register counsellors and managers, set languages / programmes / maximum
// open leads, shifts, deactivate, reset passwords. Admins change; managers see and set shifts.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import {
  activateStaff,
  createStaff,
  deactivateStaff,
  listStaff,
  resetStaffPassword,
  setStaffAvailability,
  updateStaff,
} from "../api/endpoints";
import type { StaffIn, StaffMember } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { Badge } from "../components/Badge";
import { ConfirmButton } from "../components/ConfirmButton";
import { ErrorMessage } from "../components/ErrorMessage";
import { Loading } from "../components/Loading";
import { Pager } from "../components/Pager";
import { DASH, humanize } from "../lib/format";

const ROLES = ["counsellor", "manager", "admin"];

function words(text: string): string[] {
  return text
    .split(",")
    .map((word) => word.trim())
    .filter(Boolean);
}

function StaffForm({ member, onDone }: { member?: StaffMember; onDone: () => void }) {
  const [fullName, setFullName] = useState(member?.full_name ?? "");
  const [email, setEmail] = useState(member?.email ?? "");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState(member?.role ?? "counsellor");
  const [phone, setPhone] = useState(member?.phone_e164 ?? "");
  const [languages, setLanguages] = useState((member?.languages ?? ["en"]).join(", "));
  const [programmes, setProgrammes] = useState((member?.programme_codes ?? []).join(", "));
  const [maxOpen, setMaxOpen] = useState(String(member?.max_open_leads ?? 40));
  const save = useMutation({
    mutationFn: () => {
      const body: StaffIn = {
        full_name: fullName.trim(),
        email: email.trim(),
        role,
        phone_e164: phone.trim() || null,
        languages: words(languages),
        programme_codes: words(programmes),
        max_open_leads: Number(maxOpen) || 0,
      };
      if (member) return updateStaff(member.id, body);
      return createStaff({ ...body, password });
    },
    onSuccess: onDone,
  });
  return (
    <form
      className="form-grid"
      onSubmit={(event: FormEvent) => {
        event.preventDefault();
        save.mutate();
      }}
    >
      <label>
        <span>Full name</span>
        <input value={fullName} onChange={(e) => setFullName(e.target.value)} required maxLength={150} />
      </label>
      <label>
        <span>Work email</span>
        <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
      </label>
      {!member && (
        <label>
          <span>Temporary password</span>
          <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} required minLength={10} autoComplete="new-password" />
        </label>
      )}
      <label>
        <span>Role</span>
        <select value={role} onChange={(e) => setRole(e.target.value)}>
          {ROLES.map((r) => (
            <option key={r} value={r}>
              {humanize(r)}
            </option>
          ))}
        </select>
      </label>
      <label>
        <span>Phone</span>
        <input value={phone} onChange={(e) => setPhone(e.target.value)} placeholder="+919876543210" />
      </label>
      <label>
        <span>Languages (comma separated)</span>
        <input value={languages} onChange={(e) => setLanguages(e.target.value)} placeholder="en, hi" />
      </label>
      <label>
        <span>Programmes (blank = all)</span>
        <input value={programmes} onChange={(e) => setProgrammes(e.target.value)} placeholder="NVU-OMBA, NVU-OBBA" />
      </label>
      <label>
        <span>Maximum open leads</span>
        <input type="number" min={0} max={500} value={maxOpen} onChange={(e) => setMaxOpen(e.target.value)} />
      </label>
      <div>
        <button type="submit" className="button primary" disabled={save.isPending}>
          {save.isPending ? "Saving…" : member ? "Save changes" : "Add person"}
        </button>{" "}
        <button type="button" className="button" onClick={onDone}>
          Cancel
        </button>
      </div>
      <ErrorMessage error={save.error} title="Not saved" />
    </form>
  );
}

function ResetPassword({ member }: { member: StaffMember }) {
  const [open, setOpen] = useState(false);
  const [value, setValue] = useState("");
  const reset = useMutation({ mutationFn: () => resetStaffPassword(member.id, value), onSuccess: () => setValue("") });
  if (!open) {
    return (
      <button type="button" className="button" onClick={() => setOpen(true)}>
        Reset password
      </button>
    );
  }
  return (
    <span className="inline-form">
      <input type="password" aria-label={`New password for ${member.full_name}`} value={value} onChange={(e) => setValue(e.target.value)} minLength={10} autoComplete="new-password" />
      <button type="button" className="button" disabled={value.length < 10 || reset.isPending} onClick={() => reset.mutate()}>
        Set
      </button>
      {reset.isSuccess && <span className="small">Password changed. Tell them to change it after logging in.</span>}
      <ErrorMessage error={reset.error} title="Not changed" />
    </span>
  );
}

export function StaffPage() {
  const { user } = useAuth();
  const isAdmin = user?.role === "admin";
  const queryClient = useQueryClient();
  const [page, setPage] = useState(1);
  const [q, setQ] = useState("");
  const [role, setRole] = useState("");
  const [editing, setEditing] = useState<StaffMember | "new" | null>(null);
  const staff = useQuery({ queryKey: ["staff", page, q, role], queryFn: () => listStaff(page, q, role) });
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["staff"] });
  const shift = useMutation({
    mutationFn: ({ id, value }: { id: string; value: boolean }) => setStaffAvailability(id, value),
    onSuccess: refresh,
  });
  const active = useMutation({
    mutationFn: async ({ id, value }: { id: string; value: boolean }) => {
      const result = value ? await activateStaff(id) : await deactivateStaff(id);
      return "staff" in result ? result.staff : result;
    },
    onSuccess: refresh,
  });
  return (
    <div className="page">
      <h1>Staff</h1>
      <p className="muted">
        Counsellors get leads automatically by programme, then language, then the fewest open leads, up to their maximum. Off-shift
        and inactive people get no new leads.
      </p>
      {editing && isAdmin && (
        <section className="card">
          <h2>{editing === "new" ? "Add a person" : `Edit ${editing.full_name}`}</h2>
          <StaffForm
            member={editing === "new" ? undefined : editing}
            onDone={() => {
              setEditing(null);
              refresh();
            }}
          />
        </section>
      )}
      <section className="card">
        <div className="inline-form">
          <label>
            <span>Search</span>
            <input value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} placeholder="Name or email" />
          </label>
          <label>
            <span>Role</span>
            <select value={role} onChange={(e) => { setRole(e.target.value); setPage(1); }}>
              <option value="">All</option>
              {ROLES.map((r) => (
                <option key={r} value={r}>
                  {humanize(r)}
                </option>
              ))}
            </select>
          </label>
          {isAdmin && !editing && (
            <button type="button" className="button primary" onClick={() => setEditing("new")}>
              Add a person
            </button>
          )}
        </div>
        {staff.isPending && <Loading />}
        <ErrorMessage error={staff.error ?? shift.error ?? active.error} />
        {staff.data && (
          <>
            <table className="table compact">
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Role</th>
                  <th>Languages</th>
                  <th>Programmes</th>
                  <th>Open leads</th>
                  <th>Shift</th>
                  <th>Account</th>
                  {isAdmin && <th />}
                </tr>
              </thead>
              <tbody>
                {staff.data.items.map((m) => (
                  <tr key={m.id}>
                    <td>
                      {m.full_name}
                      <div className="muted small">{m.email}</div>
                    </td>
                    <td>{humanize(m.role)}</td>
                    <td>{m.languages.join(", ") || DASH}</td>
                    <td>{m.programme_codes.join(", ") || "All"}</td>
                    <td>
                      {m.open_leads} / {m.max_open_leads}
                    </td>
                    <td>
                      <button
                        type="button"
                        className="button"
                        disabled={shift.isPending || !m.is_active}
                        onClick={() => shift.mutate({ id: m.id, value: !m.is_available })}
                        aria-label={`${m.is_available ? "Set off shift" : "Set on shift"}: ${m.full_name}`}
                      >
                        {m.is_available ? "On shift" : "Off shift"}
                      </button>
                    </td>
                    <td>{m.is_active ? <Badge tone="good">Active</Badge> : <Badge tone="bad">Inactive</Badge>}</td>
                    {isAdmin && (
                      <td>
                        <button type="button" className="button" onClick={() => setEditing(m)}>
                          Edit
                        </button>{" "}
                        <ResetPassword member={m} />{" "}
                        {m.is_active ? (
                          <ConfirmButton
                            label="Deactivate"
                            danger
                            question={`Block ${m.full_name}? Their open leads go to others when the deadline passes.`}
                            onConfirm={() => active.mutate({ id: m.id, value: false })}
                          />
                        ) : (
                          <button type="button" className="button" onClick={() => active.mutate({ id: m.id, value: true })}>
                            Activate
                          </button>
                        )}
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
            <Pager page={staff.data.page} pages={staff.data.pages} total={staff.data.total} onPage={setPage} />
          </>
        )}
      </section>
    </div>
  );
}
