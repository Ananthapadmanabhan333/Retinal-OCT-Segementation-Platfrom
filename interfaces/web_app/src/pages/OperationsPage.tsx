import { Page } from "@/components/AppShell";
import { DataTable, EmptyState, ErrorState, KeyValue, Mono, Notice, PageHeader, Section, Skeleton, StatusBadge } from "@/components/ui";
import { formatDateTime, formatRelative } from "@/lib/format";
import { useOperations } from "@/lib/queries";
import type { Operations } from "@/lib/schemas";

function ageHours(at: string | null | undefined): number | null {
  return at ? (Date.now() - new Date(at).getTime()) / 3_600_000 : null;
}

function Health({ ops }: { ops: Operations }) {
  const hb = ageHours(ops.worker?.ts);
  const backup = ageHours(ops.last_backup?.at);
  const inferenceOk = ops.inference.mode === "in-process" || ops.inference.health?.status === "ok";
  const rows: { label: string; ok: boolean; value: string }[] = [
    {
      label: "Champion Model",
      ok: !!ops.champion?.deployable,
      value: ops.champion
        ? `${ops.champion.version}${ops.champion.deployable ? "" : `: not deployable (${ops.champion.reason})`}`
        : "None active — segmentation unavailable",
    },
    { label: "Inference Service", ok: inferenceOk, value: ops.inference.mode === "service" ? `Service (${ops.inference.health?.status ?? "unknown"})` : "In-process API runtime" },
    { label: "Training Worker", ok: hb !== null && hb < 5 / 60, value: ops.worker ? `${ops.worker.state} · seen ${formatRelative(ops.worker.ts)}` : "Never reported" },
    { label: "Last Signed Backup", ok: backup !== null && backup < 26, value: ops.last_backup ? `${formatDateTime(ops.last_backup.at)}` : "None recorded" },
    { label: "Encryption at Rest", ok: ops.encryption_at_rest, value: ops.encryption_at_rest ? "Enabled" : "Off (dev store)" },
    { label: "Transport TLS", ok: ops.tls, value: ops.tls ? "Enabled" : "Off (localhost dev)" },
  ];
  return (
    <ul className="grid gap-3.5 md:grid-cols-2 xl:grid-cols-3" aria-label="Service health">
      {rows.map((r) => (
        <li key={r.label} className={`dicnn-card border-l-4 px-4 py-3.5 ${r.ok ? "border-l-ok" : "border-l-amber"}`}>
          <div className="text-xs font-medium text-muted">{r.label}</div>
          <div className="mt-1 text-sm font-semibold text-ink">{r.value}</div>
        </li>
      ))}
    </ul>
  );
}

export function OperationsPage() {
  const q = useOperations(true);
  return (
    <Page wide>
      <PageHeader
        title="System Operations"
        description="Runtime health across the champion inference service, GPU worker, signed backups, and grouped backend error telemetry."
        breadcrumbs={[{ label: "Settings", to: "/settings" }, { label: "System Operations" }]}
      />
      {q.isPending ? (
        <Skeleton className="h-48" />
      ) : q.error || !q.data ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : (
        <div className="flex flex-col gap-6">
          {!q.data.champion?.deployable && (
            <Notice tone="warning" title="No deployable champion active">
              Approve and activate a model under Model Management, or roll back to a previous champion.
            </Notice>
          )}
          <Health ops={q.data} />
          <div className="grid gap-6 lg:grid-cols-2">
            <Section title="Platform Metadata">
              <KeyValue
                items={[
                  { label: "API Version", value: q.data.api_version, mono: true },
                  { label: "Database Schema", value: q.data.database_revision ?? "unknown", mono: true },
                  { label: "Models by Status", value: Object.entries(q.data.models).map(([k, v]) => `${k}: ${v}`).join(", ") || "none" },
                  { label: "Jobs by Status", value: Object.entries(q.data.jobs).map(([k, v]) => `${k}: ${v}`).join(", ") || "none" },
                ]}
              />
            </Section>
            <Section title="GPU Compute">
              {q.data.gpu === null ? (
                <p className="text-sm text-muted">GPU is attached to the dedicated inference host.</p>
              ) : q.data.gpu.available ? (
                <KeyValue
                  items={Object.entries(q.data.gpu)
                    .filter(([k]) => ["name", "utilization_pct", "memory_used_mib", "memory_total_mib", "temperature_c"].includes(k))
                    .map(([k, v]) => ({ label: k.replaceAll("_", " "), value: String(v) }))}
                />
              ) : (
                <p className="text-sm text-muted">No NVIDIA GPU detected by the API process.</p>
              )}
            </Section>
          </div>
          <Section title="Grouped Server Errors" description="Fingerprinted exceptions stripped of request payloads." flush>
            <DataTable
              caption="Grouped server errors"
              rows={q.data.errors}
              rowKey={(e) => e.fingerprint}
              empty={<div className="p-6"><EmptyState title="Zero unhandled server errors recorded">Backend services are operating cleanly.</EmptyState></div>}
              columns={[
                { key: "t", header: "Error", cell: (e) => <span className="font-semibold text-ink">{e.error_type}</span> },
                { key: "c", header: "Component", cell: (e) => <StatusBadge status="failed" label={e.component} /> },
                { key: "r", header: "Route", cell: (e) => <Mono>{e.route}</Mono> },
                { key: "n", header: "Count", align: "right", cell: (e) => e.count },
                { key: "l", header: "Last Seen", cell: (e) => formatRelative(e.last_seen) },
                { key: "m", header: "Message", cell: (e) => <span className="line-clamp-2 max-w-lg text-xs text-ink-2">{e.message}</span> },
                { key: "id", header: "Request ID", cell: (e) => <Mono>{e.last_request_id.slice(0, 12)}</Mono> },
              ]}
            />
          </Section>
        </div>
      )}
    </Page>
  );
}
