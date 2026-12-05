import { useState, type FormEvent } from "react";

import { changePassword } from "../../api/endpoints";
import { useAuth } from "../../auth/AuthContext";
import { ErrorMessage } from "../../components/ErrorMessage";

export const MIN_PASSWORD_LENGTH = 10; // same rule as the API (password_policy.py)

export function ChangePasswordPage() {
  const { replaceToken } = useAuth();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [repeat, setRepeat] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [done, setDone] = useState(false);

  const mismatch = repeat.length > 0 && next !== repeat;
  const tooShort = next.length > 0 && next.length < MIN_PASSWORD_LENGTH;

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setDone(false);
    try {
      replaceToken(await changePassword(current, next));
      setDone(true);
      setCurrent("");
      setNext("");
      setRepeat("");
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="page narrow">
      <h1>Change password</h1>
      <p className="muted">
        At least {MIN_PASSWORD_LENGTH} characters. Changing it logs you out on other devices.
      </p>
      {done && (
        <div className="alert alert-success" role="status">
          Password changed.
        </div>
      )}
      <ErrorMessage error={error} />
      <form className="card" onSubmit={onSubmit} aria-label="Change password">
        <label className="field">
          <span>Current password</span>
          <input
            type="password"
            autoComplete="current-password"
            value={current}
            onChange={(event) => setCurrent(event.target.value)}
            required
          />
        </label>
        <label className="field">
          <span>New password</span>
          <input
            type="password"
            autoComplete="new-password"
            value={next}
            onChange={(event) => setNext(event.target.value)}
            required
          />
          {tooShort && <small className="field-error">At least {MIN_PASSWORD_LENGTH} characters.</small>}
        </label>
        <label className="field">
          <span>Repeat new password</span>
          <input
            type="password"
            autoComplete="new-password"
            value={repeat}
            onChange={(event) => setRepeat(event.target.value)}
            required
          />
          {mismatch && <small className="field-error">The two new passwords differ.</small>}
        </label>
        <button
          type="submit"
          className="primary"
          disabled={busy || !current || !next || next !== repeat || tooShort}
        >
          {busy ? "Saving…" : "Change password"}
        </button>
      </form>
    </div>
  );
}
