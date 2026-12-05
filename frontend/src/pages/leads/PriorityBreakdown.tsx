import type { JsonObject } from "../../api/types";
import { Badge } from "../../components/Badge";
import { breakdownView } from "../../lib/breakdown";
import { DASH, exclusionLabel, formatDate, humanize } from "../../lib/format";

export function PriorityBreakdown({ breakdown }: { breakdown: JsonObject | null }) {
  const view = breakdownView(breakdown);
  if (!view) return <p className="muted">Not processed yet.</p>;
  return (
    <div className="breakdown">
      {view.excluded.length > 0 ? (
        <div className="alert alert-error">
          <strong>Excluded:</strong> {view.excluded.map(exclusionLabel).join("; ")}
        </div>
      ) : (
        <table className="table compact">
          <tbody>
            {view.parts.map((part) => (
              <tr key={part.key}>
                <th scope="row">{part.label}</th>
                <td className="num">
                  {part.points} / {part.max}
                </td>
                <td className="bar-cell">
                  <span className="bar" aria-hidden="true">
                    <span style={{ width: `${(part.points / part.max) * 100}%` }} />
                  </span>
                </td>
                <td>{part.detail}</td>
              </tr>
            ))}
            <tr className="total">
              <th scope="row">Priority</th>
              <td className="num">{view.total ?? DASH} / 100</td>
              <td colSpan={2} />
            </tr>
          </tbody>
        </table>
      )}
      <dl className="facts">
        {view.segment && (
          <>
            <dt>Segment</dt>
            <dd>{view.segment}</dd>
          </>
        )}
        {view.firstChannel && (
          <>
            <dt>First contact by</dt>
            <dd>
              {humanize(view.firstChannel)}
              {view.skipCalls && (
                <>
                  {" "}
                  <Badge tone="warn">no more calls (unanswered 3+ times)</Badge>
                </>
              )}
            </dd>
          </>
        )}
        {view.opening && (
          <>
            <dt>Suggested opening</dt>
            <dd>{view.opening}</dd>
          </>
        )}
        {view.contactAfter && (
          <>
            <dt>Contact after</dt>
            <dd>{formatDate(view.contactAfter)}</dd>
          </>
        )}
        {view.course && (
          <>
            <dt>Course match</dt>
            <dd>
              “{view.course.text ?? DASH}” →{" "}
              {view.course.programmeCode ? <strong>{view.course.programmeCode}</strong> : "no programme found"}
              {view.course.method && (
                <span className="muted">
                  {" "}
                  ({humanize(view.course.method)}
                  {view.course.confidence !== null ? `, ${Math.round(view.course.confidence * 100)}%` : ""})
                </span>
              )}
            </dd>
          </>
        )}
        {view.prefilled.length > 0 && (
          <>
            <dt>Pre-filled from notes</dt>
            <dd>{view.prefilled.map(humanize).join(", ")} (the agent confirms these)</dd>
          </>
        )}
        {view.computedOn && (
          <>
            <dt>Calculated on</dt>
            <dd>{formatDate(view.computedOn)}</dd>
          </>
        )}
      </dl>
    </div>
  );
}
