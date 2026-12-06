import { Boxes, CheckCircle2, Database, FileCheck2, HardDrive, Plus, ScanLine, Search, ShieldCheck, Upload } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router";
import { useAuth } from "@/auth/AuthProvider";
import { Page } from "@/components/AppShell";
import {
  Button,
  DataTable,
  Dialog,
  EmptyState,
  ErrorState,
  Field,
  Input,
  KeyValue,
  MetricCard,
  Mono,
  Notice,
  PageHeader,
  Section,
  Select,
  Skeleton,
  StatusBadge,
  Tabs,
  Textarea,
  useToast,
} from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { formatDate, formatDateTime, formatNumber, shortHash } from "@/lib/format";
import { keys, useAction, useDataset, useDatasetCandidates, useDatasets, useModelCandidates, useModels } from "@/lib/queries";
import { DatasetSchema, ModelSchema, type RegisteredModel } from "@/lib/schemas";
import { MODEL_STATUS, ModelDetail } from "@/pages/ModelLifecycle";

// --- Screen 7: Dataset Management ---------------------------------------------------------------
export function DatasetsPage() {
  const { can } = useAuth();
  const datasets = useDatasets();
  const [selected, setSelected] = useState<string | null>(null);
  const [registerOpen, setRegisterOpen] = useState(false);
  const [query, setQuery] = useState("");

  const list = datasets.data ?? [];
  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return list;
    return list.filter(
      (d) =>
        d.name.toLowerCase().includes(q) ||
        d.version.toLowerCase().includes(q) ||
        d.notes.toLowerCase().includes(q) ||
        (d.summary.ontology_version ?? "").toLowerCase().includes(q),
    );
  }, [list, query]);

  const totals = useMemo(() => {
    const scans = list.reduce((acc, d) => acc + d.summary.n_bscans, 0);
    const volumes = list.reduce((acc, d) => acc + d.summary.n_volumes, 0);
    const annotations = list.reduce((acc, d) => acc + d.summary.n_annotations, 0);
    const coverage = scans > 0 ? Math.min(100, (annotations / scans) * 100) : null;
    return { count: list.length, scans, volumes, annotations, coverage };
  }, [list]);

  const current = selected ?? filtered[0]?.id ?? null;

  return (
    <Page wide>
      <PageHeader
        title="Dataset Management"
        description="Registered OCT dataset versions, patient-level splits, licensing governance, and cryptographic integrity checks."
        actions={
          <>
            {can("image:upload") && (
              <Link to="/upload">
                <Button variant="secondary" icon={<Upload size={15} />}>
                  Upload OCT Scan
                </Button>
              </Link>
            )}
            {can("dataset:manage") && (
              <Button variant="primary" icon={<Plus size={15} />} onClick={() => setRegisterOpen(true)}>
                Add Dataset
              </Button>
            )}
          </>
        }
      />

      {/* Row 1: 4 Overview Metric Cards matching Screen 7 */}
      <div className="mb-6 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <MetricCard
          label="Datasets"
          value={datasets.isPending ? "—" : totals.count.toLocaleString()}
          sublabel="Registered versions"
          icon={<Database size={20} />}
          tone="violet"
        />
        <MetricCard
          label="OCT B-Scans"
          value={datasets.isPending ? "—" : totals.scans.toLocaleString()}
          sublabel={`${totals.volumes.toLocaleString()} total volumes`}
          icon={<ScanLine size={20} />}
          tone="accent"
        />
        <MetricCard
          label="Annotations"
          value={datasets.isPending ? "—" : totals.annotations.toLocaleString()}
          sublabel="Verified label records"
          icon={<FileCheck2 size={20} />}
          tone="ok"
        />
        <MetricCard
          label="Annotated Coverage"
          value={datasets.isPending ? "—" : totals.coverage != null ? `${totals.coverage.toFixed(0)}%` : "—"}
          sublabel="Annotated / total B-scans"
          icon={<HardDrive size={20} />}
          tone="amber"
        />
      </div>

      <div className="grid gap-6 xl:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)]">
        <Section
          title="Registered Datasets"
          description="Select a dataset to inspect patient-level splits, ontology, sources, and SHA-256 verification."
          flush
          actions={
            <div className="relative w-56">
              <Search size={14} className="pointer-events-none absolute top-1/2 left-2.5 -translate-y-1/2 text-faint" />
              <Input
                aria-label="Filter datasets"
                placeholder="Search datasets…"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                className="h-8 pl-8 text-xs"
              />
            </div>
          }
        >
          <DataTable
            caption="Dataset versions"
            loading={datasets.isPending}
            error={datasets.error}
            onRetry={() => datasets.refetch()}
            rows={filtered}
            rowKey={(d) => d.id}
            selectedKey={current}
            onRowClick={(d) => setSelected(d.id)}
            empty={
              <div className="p-6">
                <EmptyState title={query ? "No datasets match your filter" : "No datasets registered yet"} icon={<Database size={20} />}>
                  {query ? "Try a different keyword." : "Register a prepared dataset index so models and scans can trace provenance."}
                </EmptyState>
              </div>
            }
            columns={[
              {
                key: "name",
                header: "Dataset Name",
                cell: (d) => (
                  <div>
                    <span className={`font-semibold ${d.id === current ? "text-violet" : "text-ink"}`}>{d.name || d.version}</span>
                    <span className="block text-xs text-muted">{d.notes || d.summary.ontology_version || "OCT retinal dataset"}</span>
                  </div>
                ),
              },
              { key: "scans", header: "Scans", align: "right", cell: (d) => d.summary.n_bscans.toLocaleString() },
              { key: "ann", header: "Annotations", align: "right", cell: (d) => d.summary.n_annotations.toLocaleString() },
              { key: "ver", header: "Version", cell: (d) => <Mono className="text-ink-2">{d.version}</Mono> },
              {
                key: "status",
                header: "Status",
                cell: (d) => (
                  <StatusBadge
                    status={d.status === "locked" ? "locked" : d.research_only ? "candidate" : "active"}
                    label={d.status === "locked" ? "Locked" : d.research_only ? "Research Only" : "Active"}
                  />
                ),
              },
            ]}
          />
        </Section>

        {current ? <DatasetDetail id={current} /> : <Section title="Dataset Details"><p className="text-sm text-muted">Select a dataset version to view metadata, patient splits, and integrity status.</p></Section>}
      </div>

      <RegisterDialog
        open={registerOpen}
        onClose={() => setRegisterOpen(false)}
        title="Register Dataset Version"
        description="Choose a prepared dataset index. Its SHA-256 checksum is recorded to detect downstream tampering."
        useCandidates={() => {
          const q = useDatasetCandidates(registerOpen);
          return { ...q, data: q.data?.map((c) => ({ path: c.path, label: c.version, registered: c.registered })) };
        }}
        submit={(path, notes) => api.post("/datasets", { path, notes }, { schema: DatasetSchema })}
        invalidate={[keys.datasets, keys.datasetCandidates]}
        success="Dataset version registered."
      />
    </Page>
  );
}

function DatasetDetail({ id }: { id: string }) {
  const d = useDataset(id);
  if (d.isPending) return <Section title="Dataset Details"><Skeleton className="h-56" /></Section>;
  if (d.error) return <ErrorState error={d.error} onRetry={() => d.refetch()} />;
  const ds = d.data!;
  const s = ds.summary;
  return (
    <Section
      title={ds.name || ds.version}
      description={`Registered ${formatDateTime(ds.registered_at)} by ${ds.registered_by}`}
      actions={
        ds.integrity === "verified" ? (
          <StatusBadge status="active" label="SHA-256 Verified" />
        ) : (
          <StatusBadge status="candidate" label={ds.integrity ?? "Unchecked"} />
        )
      }
    >
      <div className="flex flex-col gap-5">
        {ds.integrity === "changed" && (
          <Notice tone="danger" title="Dataset index hash mismatch">
            The index file no longer matches the registered SHA-256. Re-register as a new version before training.
          </Notice>
        )}
        {ds.integrity === "missing" && (
          <Notice tone="warning" title="Index file not found on host">
            The dataset record exists, but its index file is not mounted at the registered path.
          </Notice>
        )}
        {ds.research_only && (
          <Notice tone="warning" title="Research use only licence restriction">
            Contains non-commercial source data. Models trained on this dataset cannot be promoted for commercial deployment.
          </Notice>
        )}

        <KeyValue
          columns={2}
          items={[
            { label: "Volumes", value: s.n_volumes.toLocaleString() },
            { label: "B-scans", value: s.n_bscans.toLocaleString() },
            { label: "Subjects", value: s.n_subjects.toLocaleString() },
            { label: "Annotations", value: `${s.n_annotations.toLocaleString()} (${s.n_annotations_excluded} excl.)` },
            { label: "Ontology", value: s.ontology_version ?? "—" },
            { label: "Devices", value: s.devices.join(", ") || "—" },
            { label: "Index SHA-256", value: shortHash(ds.index_sha256, 20), mono: true },
          ]}
        />

        <div>
          <h3 className="mb-2 text-xs font-semibold tracking-wide text-muted uppercase">Sources &amp; Licensing</h3>
          <ul className="divide-y divide-line rounded-xl border border-line bg-porcelain/50">
            {s.sources.map((src) => (
              <li key={src.source_id} className="flex items-center justify-between gap-3 px-3.5 py-2.5 text-xs">
                <span className="font-semibold text-ink">{src.source_id}</span>
                <span className="text-right text-muted">
                  {src.licence ?? "Unspecified"}
                  {src.commercial_use && (
                    <span className={`ml-2 font-semibold ${src.commercial_use === "granted" ? "text-ok" : "text-amber"}`}>
                      · commercial: {src.commercial_use}
                    </span>
                  )}
                </span>
              </li>
            ))}
          </ul>
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div className="rounded-xl border border-line bg-porcelain/50 p-3.5">
            <h3 className="mb-2 text-xs font-semibold text-ink">Diagnosis Groups (B-scans)</h3>
            <KeyValue items={Object.entries(s.diagnosis_groups).map(([g, c]) => ({ label: g, value: c.toLocaleString() }))} />
          </div>
          <div className="rounded-xl border border-line bg-porcelain/50 p-3.5">
            <h3 className="mb-2 text-xs font-semibold text-ink">Patient-Level Splits</h3>
            {s.splits.length > 0 ? (
              <ul className="flex flex-col gap-2 text-xs">
                {s.splits.map((sp) => (
                  <li key={sp.split_id}>
                    <Mono className="font-semibold text-violet">{sp.split_id}</Mono>
                    <p className="mt-0.5 text-muted">{formatCounts(sp.counts)}</p>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-xs text-muted">No splits defined.</p>
            )}
          </div>
        </div>
      </div>
    </Section>
  );
}

function formatCounts(counts: unknown): string {
  if (!counts || typeof counts !== "object") return "—";
  return Object.entries(counts as Record<string, unknown>)
    .map(([k, v]) => `${k}: ${typeof v === "object" && v ? Object.entries(v as Record<string, unknown>).map(([a, b]) => `${b} ${a}`).join(", ") : String(v)}`)
    .join("; ");
}

// --- Shared Register Dialog ---------------------------------------------------------------------
function RegisterDialog({
  open,
  onClose,
  title,
  description,
  useCandidates,
  submit,
  invalidate,
  success,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  description: string;
  useCandidates: () => { data?: { path: string; label: string; registered: boolean; detail?: string }[]; isPending: boolean; error: unknown };
  submit: (path: string, notes: string) => Promise<unknown>;
  invalidate: readonly (readonly unknown[])[];
  success: string;
}) {
  const { notify } = useToast();
  const candidates = useCandidates();
  const [path, setPath] = useState("");
  const [notes, setNotes] = useState("");
  const action = useAction(() => submit(path, notes), invalidate.map((k) => [...k]));
  const options = candidates.data?.filter((c) => !c.registered) ?? [];
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={title}
      description={description}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant="primary"
            busy={action.isPending}
            disabled={!path}
            onClick={() =>
              action.mutate(undefined, {
                onSuccess: () => {
                  notify(success);
                  setPath("");
                  setNotes("");
                  onClose();
                },
              })
            }
          >
            Register
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-4">
        {action.error && <Notice tone="danger">{action.error instanceof ApiError ? action.error.userMessage : "Registration failed."}</Notice>}
        {candidates.error ? (
          <ErrorState error={candidates.error} />
        ) : candidates.isPending ? (
          <Skeleton className="h-9" />
        ) : options.length ? (
          <Field label="Available artifact" htmlFor="candidate">
            <Select id="candidate" value={path} onChange={(e) => setPath(e.target.value)}>
              <option value="">Choose…</option>
              {options.map((c) => (
                <option key={c.path} value={c.path}>
                  {c.label}
                  {c.detail ? ` (${c.detail})` : ""}
                </option>
              ))}
            </Select>
          </Field>
        ) : (
          <p className="text-sm text-muted">All discovered artifacts on the server are already registered.</p>
        )}
        <Field label="Governance Notes" htmlFor="notes" optional>
          <Textarea id="notes" value={notes} onChange={(e) => setNotes(e.target.value)} maxLength={2000} />
        </Field>
      </div>
    </Dialog>
  );
}

// --- Screen 8: Model Management -----------------------------------------------------------------
type ModelFilter = "all" | "active" | "candidates" | "archived";

function ModelWaveThumb({ active }: { active: boolean }) {
  return (
    <div
      className={`relative flex h-16 w-28 shrink-0 items-center justify-center overflow-hidden rounded-xl border ${
        active ? "border-violet/40 bg-viewer" : "border-viewer-line bg-viewer"
      }`}
    >
      <svg viewBox="0 0 120 64" className="h-full w-full" aria-hidden="true">
        <defs>
          <linearGradient id="mWave" x1="0%" y1="0%" x2="100%" y2="0%">
            <stop offset="0%" stopColor="#8B5CF6" />
            <stop offset="50%" stopColor={active ? "#34D399" : "#38BDF8"} />
            <stop offset="100%" stopColor="#E879F9" />
          </linearGradient>
        </defs>
        <path d="M0 28 C28 18, 48 44, 62 34 C78 22, 98 20, 120 28" fill="none" stroke="url(#mWave)" strokeWidth="2.4" />
        <path d="M0 36 C28 28, 48 48, 62 40 C78 30, 98 30, 120 36" fill="none" stroke="#A78BFA" strokeWidth="1.6" opacity="0.7" />
        <path d="M0 44 C30 40, 50 52, 62 46 C78 40, 98 40, 120 44" fill="none" stroke="#7028E8" strokeWidth="1.2" opacity="0.5" />
      </svg>
    </div>
  );
}

export function ModelsPage() {
  const { can } = useAuth();
  const models = useModels();
  const [registerOpen, setRegisterOpen] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [filter, setFilter] = useState<ModelFilter>("all");
  const [search, setSearch] = useState("");

  const allModels = models.data ?? [];
  const filteredModels = useMemo(() => {
    const q = search.trim().toLowerCase();
    return allModels.filter((m) => {
      if (filter === "active" && m.status !== "active") return false;
      if (filter === "candidates" && !["registered", "candidate", "validated", "gates_failed", "approved"].includes(m.status)) return false;
      if (filter === "archived" && !["superseded", "retired", "rejected"].includes(m.status)) return false;
      if (q && !m.version.toLowerCase().includes(q) && !m.architecture.toLowerCase().includes(q) && !m.dataset_version.toLowerCase().includes(q)) {
        return false;
      }
      return true;
    });
  }, [allModels, filter, search]);

  const manage = can("model:manage");

  return (
    <Page wide>
      <PageHeader
        title="Model Management"
        description="Champion–challenger model registry. Candidate models never replace the active champion automatically; promotion requires validation gates, second-person approval, and explicit activation."
        actions={
          manage && (
            <Button variant="primary" icon={<Plus size={15} />} onClick={() => setRegisterOpen(true)}>
              Register Model
            </Button>
          )
        }
      />

      <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
        <Tabs
          label="Model lifecycle filter"
          value={filter}
          onChange={setFilter}
          tabs={[
            { id: "all", label: "All Models", badge: <span className="tabular text-xs text-muted">{allModels.length}</span> },
            { id: "active", label: "Champion" },
            { id: "candidates", label: "Candidates" },
            { id: "archived", label: "Archived" },
          ]}
        />
        <div className="relative w-64">
          <Search size={14} className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-faint" />
          <Input placeholder="Filter version or architecture…" value={search} onChange={(e) => setSearch(e.target.value)} className="pl-8" />
        </div>
      </div>

      <div className="flex flex-col gap-5">
        {models.error ? (
          <ErrorState error={models.error} onRetry={() => models.refetch()} />
        ) : models.isPending ? (
          <div className="flex flex-col gap-3">
            <Skeleton className="h-24 rounded-2xl" />
            <Skeleton className="h-24 rounded-2xl" />
          </div>
        ) : filteredModels.length === 0 ? (
          <Section>
            <EmptyState title="No models in this view" icon={<Boxes size={20} />}>
              Register a trained checkpoint from your experiment runs to begin validation gate evaluation.
            </EmptyState>
          </Section>
        ) : (
          <div className="flex flex-col gap-3.5">
            {filteredModels.map((m: RegisteredModel) => {
              const isSelected = selected === m.id;
              const meta = MODEL_STATUS[m.status];
              return (
                <div
                  key={m.id}
                  onClick={() => setSelected(isSelected ? null : m.id)}
                  className={`dicnn-card flex cursor-pointer flex-wrap items-center justify-between gap-4 p-4 transition-all hover:border-violet/35 hover:shadow-[var(--shadow-card-hover)] ${
                    isSelected ? "border-violet ring-2 ring-violet/15" : ""
                  }`}
                >
                  <div className="flex min-w-0 items-center gap-4">
                    <ModelWaveThumb active={m.status === "active"} />
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2.5">
                        <h2 className="truncate text-base font-bold text-ink">
                          {m.version} <span className="font-normal text-muted">({m.architecture})</span>
                        </h2>
                        <StatusBadge status={meta?.badge ?? m.status} label={meta?.label ?? m.status} />
                      </div>
                      <div className="mt-1.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted">
                        <span>
                          Val. Dice: <strong className="tabular text-ink">{formatNumber(m.metrics.val_dice_fg)}</strong>
                        </span>
                        <span>
                          Val. IoU: <strong className="tabular text-ink">{formatNumber(m.metrics.val_iou_fg)}</strong>
                        </span>
                        <span>
                          Dataset: <strong className="text-ink-2">{m.dataset_version}</strong>
                        </span>
                        <span>
                          Epoch: <strong className="tabular text-ink-2">{m.epoch}</strong>
                        </span>
                        <span>
                          Predictions: <strong className="tabular text-ink-2">{m.predictions ?? 0}</strong>
                        </span>
                      </div>
                    </div>
                  </div>

                  <div className="flex items-center gap-3">
                    <div className="text-right text-xs text-muted">
                      <div className="font-medium text-ink-2">
                        {m.status === "active" ? "Deployed" : "Registered"}: {formatDate(m.status_changed_at ?? m.registered_at)}
                      </div>
                      <div className="mt-0.5 text-[11px] text-faint">
                        {m.method ? `Incremental (${m.method})` : "Trained checkpoint"}
                      </div>
                    </div>
                    <Button
                      size="sm"
                      variant={isSelected ? "primary" : "secondary"}
                      icon={m.status === "active" ? <CheckCircle2 size={14} /> : <ShieldCheck size={14} />}
                      onClick={(e) => {
                        e.stopPropagation();
                        setSelected(isSelected ? null : m.id);
                      }}
                    >
                      {isSelected ? "Hide Details" : "Inspect & Govern"}
                    </Button>
                  </div>
                </div>
              );
            })}
          </div>
        )}

        {selected && <ModelDetail modelId={selected} onClose={() => setSelected(null)} />}
      </div>

      <RegisterDialog
        open={registerOpen}
        onClose={() => setRegisterOpen(false)}
        title="Register Model Checkpoint"
        description="Weights are SHA-256 hashed and checked against the checkpoint manifest prior to registration."
        useCandidates={() => {
          const q = useModelCandidates(registerOpen);
          return {
            ...q,
            data: q.data?.map((c) => ({
              path: c.path,
              label: c.run,
              registered: c.registered || !c.has_config,
              detail: `${c.architecture}, epoch ${c.epoch}, val Dice ${formatNumber(c.metrics.val_dice_fg)}`,
            })),
          };
        }}
        submit={(path, notes) => api.post("/models", { path, notes }, { schema: ModelSchema })}
        invalidate={[keys.models, keys.modelCandidates]}
        success="Model checkpoint registered."
      />
    </Page>
  );
}
