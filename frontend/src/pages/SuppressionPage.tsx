import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { addSuppression, deleteSuppression, listSuppression } from "../api/endpoints";
import type { SuppressionReason } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { ConfirmButton } from "../components/ConfirmButton";
import { ErrorMessage } from "../components/ErrorMessage";
import { Loading } from "../components/Loading";
import { Pager } from "../components/Pager";
import { DASH, formatDateTime, formatPhone, humanize } from "../lib/format";

const REASONS: SuppressionReason[] = ["opted_out", "complaint", "wrong_number", "legal"];

export function SuppressionPage() {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState<string | undefined>(undefined);
  const [phone, setPhone] = useState("");
  const [email, setEmail] = useState("");
  const [reason, setReason] = useState<SuppressionReason>("opted_out");

  const entries = useQuery({
    queryKey: ["suppression", page, query],
    queryFn: () => listSuppression(page, query),
    placeholderData: keepPreviousData,
  });
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["suppression"] });
  const add = useMutation({
    mutationFn: () => addSuppression({ phone: phone.trim() || null, email: email.trim() || null, reason }),
    onSuccess: () => {
      setPhone("");
      setEmail("");
      refresh();
    },
  });
  const remove = useMutation({ mutationFn: deleteSuppression, onSuccess: refresh });

  function onSearch(event: FormEvent) {
    event.preventDefault();
    setPage(1);
    setQuery(search.trim().length >= 3 ? search.trim() : undefined);
  }
  function onAdd(event: FormEvent) {
    event.preventDefault();
    add.mutate();
  }

  return (
    <div className="page">
      <h1>Do-not-contact list</h1>
      <p className="muted">
        Phones and emails here are never contacted, whatever list they appear in. Opt-outs and DND
        rows from imports are added automatically.
      </p>
      <section className="card">
        <h2>Add</h2>
        <form className="filters" onSubmit={onAdd} aria-label="Add to do-not-contact list">
          <label className="field inline">
            <span>Phone</span>
            <input value={phone} onChange={(event) => setPhone(event.target.value)} placeholder="98201 45678" />
          </label>
          <label className="field inline">
            <span>Email</span>
            <input type="email" value={email} onChange={(event) => setEmail(event.target.value)} />
          </label>
          <label className="field inline">
            <span>Reason</span>
            <select value={reason} onChange={(event) => setReason(event.target.value as SuppressionReason)}>
              {REASONS.map((item) => (
                <option key={item} value={item}>
                  {humanize(item)}
                </option>
              ))}
            </select>
          </label>
          <button type="submit" className="primary" disabled={add.isPending || (!phone.trim() && !email.trim())}>
            Add
          </button>
        </form>
        <ErrorMessage error={add.error} />
      </section>

      <form className="filters" onSubmit={onSearch} aria-label="Search the list">
        <label className="field inline grow">
          <span>Search (phone or part of an email, 3+ characters)</span>
          <input type="search" value={search} onChange={(event) => setSearch(event.target.value)} />
        </label>
        <button type="submit">Search</button>
      </form>
      <ErrorMessage error={remove.error} />
      <ErrorMessage error={entries.error} />
      {entries.isPending && <Loading />}
      {entries.data && (
        <>
          {entries.data.items.length === 0 ? (
            <p className="empty">{query ? "No match." : "The list is empty."}</p>
          ) : (
            <table className="table">
              <thead>
                <tr>
                  <th>Phone</th>
                  <th>Email</th>
                  <th>Reason</th>
                  <th>Added</th>
                  {user?.role === "admin" && <th />}
                </tr>
              </thead>
              <tbody>
                {entries.data.items.map((entry) => (
                  <tr key={entry.id}>
                    <td>{formatPhone(entry.phone_e164)}</td>
                    <td>{entry.email ?? DASH}</td>
                    <td>{humanize(entry.reason)}</td>
                    <td>{formatDateTime(entry.created_at)}</td>
                    {user?.role === "admin" && (
                      <td>
                        <ConfirmButton
                          label="Remove"
                          question={
                            entry.reason === "opted_out"
                              ? "This only removes the list entry: a lead who sent STOP stays blocked. To allow contact again, use Lift opt-out on the lead's page. Remove anyway?"
                              : "They may be contacted again. Remove?"
                          }
                          confirmLabel="Remove"
                          danger
                          disabled={remove.isPending}
                          onConfirm={() => remove.mutate(entry.id)}
                        />
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <Pager page={entries.data.page} pages={entries.data.pages} total={entries.data.total} onPage={setPage} />
        </>
      )}
    </div>
  );
}
