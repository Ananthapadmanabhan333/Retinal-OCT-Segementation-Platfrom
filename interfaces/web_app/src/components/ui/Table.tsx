import type { ReactNode } from "react";
import { EmptyState, ErrorState, Skeleton } from "./Feedback";

export type Column<T> = {
  key: string;
  header: ReactNode;
  cell: (row: T) => ReactNode;
  align?: "left" | "right";
  width?: string;
};

/** Data table with built-in loading, error and empty states. */
export function DataTable<T>({ columns, rows, rowKey, loading, error, onRetry, empty, onRowClick, caption, selectedKey }: {
  columns: Column<T>[];
  rows: T[] | undefined;
  rowKey: (row: T) => string;
  loading?: boolean;
  error?: unknown;
  onRetry?: () => void;
  empty?: ReactNode;
  onRowClick?: (row: T) => void;
  caption: string;
  selectedKey?: string | null;
}) {
  if (error) return <div className="p-4"><ErrorState error={error} onRetry={onRetry} /></div>;
  if (!loading && rows && rows.length === 0) return <>{empty ?? <div className="p-5"><EmptyState title="Nothing here yet" /></div>}</>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-sm">
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr className="border-b border-line bg-porcelain/70">
            {columns.map((c) => (
              <th
                key={c.key}
                scope="col"
                style={c.width ? { width: c.width } : undefined}
                className={`px-3.5 py-2.5 text-xs font-semibold tracking-wide whitespace-nowrap text-muted first:pl-5 last:pr-5 ${c.align === "right" ? "text-right" : "text-left"}`}
              >
                {c.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {loading && !rows
            ? Array.from({ length: 4 }, (_, i) => (
                <tr key={i} className="border-b border-line last:border-0">
                  {columns.map((c) => (
                    <td key={c.key} className="px-3.5 py-3.5 first:pl-5 last:pr-5">
                      <Skeleton className="h-4 w-3/4" />
                    </td>
                  ))}
                </tr>
              ))
            : rows?.map((row) => {
                const k = rowKey(row);
                const active = selectedKey != null && k === selectedKey;
                return (
                  <tr
                    key={k}
                    onClick={onRowClick ? () => onRowClick(row) : undefined}
                    className={`border-b border-line transition-colors last:border-0 ${
                      active ? "bg-lavender/55" : ""
                    } ${onRowClick ? "cursor-pointer hover:bg-porcelain" : ""}`}
                  >
                    {columns.map((c) => (
                      <td key={c.key} className={`px-3.5 py-3 align-middle first:pl-5 last:pr-5 ${c.align === "right" ? "tabular text-right" : ""}`}>
                        {c.cell(row)}
                      </td>
                    ))}
                  </tr>
                );
              })}
        </tbody>
      </table>
    </div>
  );
}
