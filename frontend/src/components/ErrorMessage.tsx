import { ApiError, detailLines } from "../api/client";

/** An error from the API (or anything else) with its details and the request id for support. */
export function ErrorMessage({ error, title }: { error: unknown; title?: string }) {
  if (!error) return null;
  const api = error instanceof ApiError ? error : null;
  const message = error instanceof Error ? error.message : String(error);
  const lines = api ? detailLines(api.details) : [];
  return (
    <div className="alert alert-error" role="alert">
      {title && <strong>{title}: </strong>}
      {message}
      {lines.length > 0 && (
        <ul>
          {lines.map((line, index) => (
            <li key={index}>{line}</li>
          ))}
        </ul>
      )}
      {api?.requestId && <div className="request-id">Request id: {api.requestId}</div>}
    </div>
  );
}
