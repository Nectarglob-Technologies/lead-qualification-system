import type { Mapping } from "../../lib/wizard";

interface Props {
  mapping: Mapping;
  fields: Record<string, string>;
  duplicates: string[];
  onChange: (column: string, field: string | null) => void;
  disabled?: boolean;
}

/** One row per column of the file: which lead field it fills (or "ignore"). */
export function MappingTable({ mapping, fields, duplicates, onChange, disabled }: Props) {
  const columns = Object.keys(mapping);
  return (
    <table className="table compact mapping">
      <thead>
        <tr>
          <th>Column in your file</th>
          <th>Saved as</th>
        </tr>
      </thead>
      <tbody>
        {columns.map((column) => {
          const field = mapping[column];
          const duplicate = field !== null && duplicates.includes(field);
          return (
            <tr key={column} className={field ? undefined : "ignored"}>
              <td>
                <label htmlFor={`map-${column}`}>{column}</label>
              </td>
              <td>
                <select
                  id={`map-${column}`}
                  value={field ?? ""}
                  disabled={disabled}
                  aria-invalid={duplicate || undefined}
                  onChange={(event) => onChange(column, event.target.value || null)}
                >
                  <option value="">— ignore this column —</option>
                  {Object.entries(fields).map(([code, label]) => (
                    <option key={code} value={code}>
                      {label} ({code})
                    </option>
                  ))}
                  {field && !(field in fields) && <option value={field}>{field}</option>}
                </select>
                {duplicate && <small className="field-error">Also chosen for another column.</small>}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
