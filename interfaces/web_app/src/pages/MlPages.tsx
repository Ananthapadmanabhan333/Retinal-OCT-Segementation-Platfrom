import DOMPurify from "dompurify";
import { Cpu, FileText, FlaskConical, Play, Search, Terminal, XCircle } from "lucide-react";
import { marked } from "marked";
import { useMemo, useState } from "react";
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
  LineChart,
  Loading,
  Mono,
  Notice,
  PageHeader,
  ProgressBar,
  Section,
  Select,
  Skeleton,
  StatusBadge,
  Tabs,
  Textarea,
  useToast,
} from "@/components/ui";
import { api, API, ApiError } from "@/lib/api";
import { formatDateTime, formatNumber, formatRelative } from "@/lib/format";
import {
  keys,
  useAction,
  useCompute,
  useConfigs,
  useExperiment,
  useExperiments,
  useJobLog,
  useJobs,
  useModels,
  useReport,
  useReports,
} from "@/lib/queries";
import { JobSchema, type Job } from "@/lib/schemas";

const KIND_LABEL: Record<Job["kind"], string> = {
  train: "Train Model",
  compare: "Architecture Comparison",
  uncertainty: "Uncertainty Evaluation",
  learn: "Incremental Learning",
  gates: "Validation Gates",
};

type MainTab = "experiments" | "jobs" | "reports";

/** Screen 9: Unified Training & Experiments workspace matching the DICNN design reference. */
export function TrainingPage({ defaultTab = "experiments" }: { defaultTab?: MainTab }) {
  const { can } = useAuth();
  const [tab, setTab] = useState<MainTab>(defaultTab);
  const [newJobOpen, setNewJobOpen] = useState(false);
  const [selectedRun, setSelectedRun] = useState<string | null>(null);
  const [selectedJobId, setSelectedJobId] = useState<string | null>(null);
  const [reportId, setReportId] = useState<string | null>(null);
  const [search, setSearch] = useState("");

  const runs = useExperiments();
  const jobs = useJobs();
  const reports = useReports();

  const filteredRuns = useMemo(() => {
    const q = search.trim().toLowerCase();
    const list = runs.data ?? [];
    if (!q) return list;
    return list.filter(
      (r) =>
        (r.name ?? "").toLowerCase().includes(q) ||
        r.run.toLowerCase().includes(q) ||
        (r.architecture ?? "").toLowerCase().includes(q) ||
        (r.dataset_version ?? "").toLowerCase().includes(q),
    );
  }, [runs.data, search]);

  const currentRun = selectedRun ?? filteredRuns[0]?.run ?? null;
  const currentJob = jobs.data?.find((j) => j.id === selectedJobId) ?? jobs.data?.[0] ?? null;
  const activeCount = (jobs.data ?? []).filter((j) => j.status === "running" || j.status === "queued").length;

  return (
    <Page wide>
      <PageHeader
        title="Training & Experiments"
        description="Track model experiments, inspect validation Dice/IoU & loss curves, launch GPU training jobs, and stream live worker logs."
        actions={
          can("job:manage") && (
            <Button variant="primary" icon={<Play size={14} />} onClick={() => setNewJobOpen(true)}>
              New Training Job
            </Button>
          )
        }
      />

      <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
        <Tabs
          label="Training & Experiments view"
          value={tab}
          onChange={setTab}
          tabs={[
            { id: "experiments", label: "Experiments", badge: runs.data ? <span className="tabular text-xs text-muted">{runs.data.length}</span> : undefined },
            {
              id: "jobs",
              label: "Training Jobs",
              badge: activeCount > 0 ? <span className="tabular rounded-full bg-lavender px-1.5 text-xs font-semibold text-violet">{activeCount}</span> : undefined,
            },
            { id: "reports", label: "Results & Reports", badge: reports.data ? <span className="tabular text-xs text-muted">{reports.data.length}</span> : undefined },
          ]}
        />
        {tab === "experiments" && (
          <div className="relative w-64">
            <Search size={14} className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-faint" />
            <Input placeholder="Filter experiments…" value={search} onChange={(e) => setSearch(e.target.value)} className="pl-8" />
          </div>
        )}
      </div>

      {tab === "experiments" && (
        <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)]">
          <div className="flex flex-col gap-6">
            <Section title="Experiment Runs" flush>
              <DataTable
                caption="Experiments"
                loading={runs.isPending}
                error={runs.error}
                onRetry={() => runs.refetch()}
                rows={filteredRuns}
                rowKey={(r) => r.run}
                selectedKey={currentRun}
                onRowClick={(r) => setSelectedRun(r.run)}
                empty={
                  <div className="p-6">
                    <EmptyState title="No experiment runs recorded" icon={<FlaskConical size={20} />}>
                      Launch a training job or run the engine CLI to populate validation metrics and epoch trajectories.
                    </EmptyState>
                  </div>
                }
                columns={[
                  {
                    key: "id",
                    header: "Experiment",
                    cell: (r) => (
                      <div>
                        <span className={`font-semibold ${r.run === currentRun ? "text-violet" : "text-ink"}`}>{r.name ?? r.run}</span>
                        <span className="block font-mono text-[11px] text-muted">{r.run}</span>
                      </div>
                    ),
                  },
                  { key: "arch", header: "Model", cell: (r) => r.architecture ?? "—" },
                  {
                    key: "dataset",
                    header: "Dataset",
                    cell: (r) => <span className="rounded-md bg-lavender px-2 py-0.5 text-xs font-medium text-violet">{r.dataset_version ?? "—"}</span>,
                  },
                  { key: "status", header: "Status", cell: (r) => <StatusBadge status={r.state} /> },
                  { key: "best", header: "Best Dice", align: "right", cell: (r) => <strong className="text-ink">{formatNumber(r.best_metrics.val_dice_fg)}</strong> },
                  { key: "epochs", header: "Epochs", align: "right", cell: (r) => `${r.epochs_run}/${r.max_epochs ?? "—"}` },
                  { key: "mod", header: "Updated", cell: (r) => formatRelative(r.modified) },
                ]}
              />
            </Section>
            <ComputeSection />
          </div>

          <div className="flex flex-col gap-6">
            {currentRun ? (
              <RunProgressPanel run={currentRun} onReport={(id) => setReportId(id)} />
            ) : (
              <Section title="Training Progress">
                <p className="text-sm text-muted">Select an experiment run to visualize validation Dice, IoU, and loss curves.</p>
              </Section>
            )}
          </div>
        </div>
      )}

      {tab === "jobs" && (
        <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)]">
          <Section title="Job Queue & History" flush>
            <DataTable
              caption="Training jobs"
              loading={jobs.isPending}
              error={jobs.error}
              onRetry={() => jobs.refetch()}
              rows={jobs.data}
              rowKey={(j) => j.id}
              selectedKey={currentJob?.id ?? null}
              onRowClick={(j) => setSelectedJobId(j.id)}
              empty={
                <div className="p-6">
                  <EmptyState title="No training jobs queued" icon={<Cpu size={20} />}>
                    Start a new training, architecture comparison, or uncertainty evaluation job using validated configuration files.
                  </EmptyState>
                </div>
              }
              columns={[
                { key: "kind", header: "Job Type", cell: (j) => <span className={`font-semibold ${j.id === currentJob?.id ? "text-violet" : "text-ink"}`}>{KIND_LABEL[j.kind]}</span> },
                { key: "what", header: "Configuration", cell: (j) => <span className="line-clamp-1 max-w-56 text-ink-2">{describeJob(j)}</span> },
                { key: "status", header: "Status", cell: (j) => <StatusBadge status={j.status} /> },
                {
                  key: "progress",
                  header: "Epoch / Progress",
                  width: "8.5rem",
                  cell: (j) => (j.status === "running" ? <ProgressBar value={j.progress} label="Job progress" /> : j.status === "succeeded" ? "100%" : "—"),
                },
                { key: "by", header: "Triggered By", cell: (j) => j.created_by },
                { key: "when", header: "Created", cell: (j) => formatRelative(j.created_at) },
              ]}
            />
          </Section>

          <div className="flex flex-col gap-6">
            <ComputeSection />
            {currentJob && <JobDetail job={currentJob} />}
          </div>
        </div>
      )}

      {tab === "reports" && (
        <Section title="Generated Experiment Reports" flush>
          <DataTable
            caption="Experiment reports"
            loading={reports.isPending}
            error={reports.error}
            rows={reports.data}
            rowKey={(r) => r.id}
            onRowClick={(r) => setReportId(r.id)}
            empty={
              <div className="p-6">
                <EmptyState title="No evaluation reports generated" icon={<FileText size={20} />}>
                  Engine-generated comparison and uncertainty evaluation reports appear here once jobs complete.
                </EmptyState>
              </div>
            }
            columns={[
              { key: "id", header: "Report ID", cell: (r) => <Mono className="font-semibold text-violet">{r.id}</Mono> },
              {
                key: "kind",
                header: "Report Type",
                cell: (r) => ({ comparison: "Architecture comparison", uncertainty: "Uncertainty evaluation", run: "Training run" })[r.kind] ?? r.kind,
              },
              { key: "mod", header: "Generated", cell: (r) => formatDateTime(r.modified) },
            ]}
          />
        </Section>
      )}

      <NewJobDialog open={newJobOpen} onClose={() => setNewJobOpen(false)} />
      <ReportDialog id={reportId} onClose={() => setReportId(null)} />
    </Page>
  );
}

export function ExperimentsPage() {
  return <TrainingPage defaultTab="experiments" />;
}

function describeJob(j: Job): string {
  const p = j.params as Record<string, unknown>;
  if (j.kind === "train") return String(p.config ?? "—");
  if (j.kind === "compare") return `${(p.configs as string[] | undefined)?.join(" vs ") ?? "—"}`;
  if (j.kind === "learn") return `${String(p.method ?? "")} from ${String(p.champion_version ?? "")} (${(p.entry_ids as string[] | undefined)?.length ?? 0} corrections)`;
  if (j.kind === "gates") return `${String(p.model_version ?? "")} vs ${String(p.champion_version ?? "")}`;
  return `${String(p.model_version ?? "")} (${String(p.samples ?? "")} MC samples)`;
}

function ComputeSection() {
  const c = useCompute();
  const g = c.data?.gpu;
  const w = c.data?.worker;
  return (
    <Section
      title="GPU & Training Worker"
      actions={
        w && <StatusBadge status={w.alive ? "active" : "stopped"} label={w.alive ? w.state.replaceAll("_", " ") : "Worker Offline"} />
      }
    >
      {c.isPending ? (
        <Skeleton className="h-20" />
      ) : c.error ? (
        <ErrorState error={c.error} />
      ) : (
        <div className="flex flex-col gap-3.5">
          {!w?.alive && (
            <Notice tone="warning" title="GPU worker offline">
              Queued jobs wait until a worker starts: <code className="font-mono text-xs">uv run --frozen rls-api worker</code>
            </Notice>
          )}
          <KeyValue
            columns={2}
            items={[
              { label: "GPU Device", value: g?.available ? g.name : "Not detected" },
              ...(g?.available
                ? [
                    { label: "GPU Utilisation", value: `${g.utilization_pct ?? 0}%` },
                    { label: "VRAM Usage", value: `${Math.round(g.memory_used_mib ?? 0)} / ${Math.round(g.memory_total_mib ?? 0)} MiB` },
                  ]
                : []),
              { label: "Worker Heartbeat", value: w ? `${w.age_seconds}s ago` : "Never reported" },
            ]}
          />
          {g?.available && g.memory_total_mib ? (
            <ProgressBar value={(g.memory_used_mib ?? 0) / g.memory_total_mib} label="GPU memory usage" />
          ) : null}
        </div>
      )}
    </Section>
  );
}

function JobDetail({ job }: { job: Job }) {
  const { can } = useAuth();
  const { notify } = useToast();
  const log = useJobLog(job.status === "queued" ? null : job.id);
  const cancel = useAction(() => api.post(`/jobs/${job.id}/cancel`, undefined, { schema: JobSchema }), [keys.jobs]);
  const report = typeof job.result.report === "string" ? job.result.report : null;
  return (
    <Section
      title={KIND_LABEL[job.kind]}
      description={describeJob(job)}
      actions={
        can("job:manage") &&
        (job.status === "queued" || job.status === "running") && (
          <Button
            size="sm"
            variant="danger"
            icon={<XCircle size={14} />}
            busy={cancel.isPending}
            disabled={job.cancel_requested}
            onClick={() =>
              cancel.mutate(undefined, {
                onSuccess: () => notify(job.status === "queued" ? "Job cancelled." : "Cancellation requested."),
                onError: (e) => notify(e instanceof ApiError ? e.userMessage : "Cancel failed.", "danger"),
              })
            }
          >
            {job.cancel_requested ? "Cancelling…" : "Cancel Job"}
          </Button>
        )
      }
    >
      <div className="flex flex-col gap-4">
        <KeyValue
          items={[
            { label: "Status", value: <StatusBadge status={job.status} /> },
            { label: "Message", value: job.message || "—" },
            { label: "Started", value: formatDateTime(job.started_at) },
            { label: "Finished", value: formatDateTime(job.finished_at) },
            { label: "Exit code", value: job.exit_code ?? "—" },
            ...(report ? [{ label: "Report", value: <Mono>{report}</Mono> }] : []),
          ]}
        />
        {job.status !== "queued" && (
          <div>
            <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-ink">
              <Terminal size={14} className="text-violet" />
              Training Logs
            </div>
            <pre className="max-h-72 overflow-auto rounded-xl border border-viewer-line bg-viewer p-3.5 font-mono text-[11px] leading-5 text-viewer-text">
              {log.isPending ? "Streaming log…" : log.data?.lines.join("\n") || "No log output yet."}
            </pre>
            {log.data?.truncated && <p className="mt-1 text-[11px] text-muted">Showing trailing 400 lines.</p>}
          </div>
        )}
      </div>
    </Section>
  );
}

function RunProgressPanel({ run, onReport }: { run: string; onReport: (id: string) => void }) {
  const e = useExperiment(run);
  if (e.isPending) return <Section title="Training Progress"><Skeleton className="h-72" /></Section>;
  if (e.error) return <ErrorState error={e.error} onRetry={() => e.refetch()} />;
  const d = e.data!;
  const h = d.history;
  const pts = (key: string) => h.map((r) => ({ x: r.epoch ?? 0, y: r[key] ?? Number.NaN }));

  return (
    <div className="flex flex-col gap-5">
      <Section
        title="Training Progress"
        description={`${d.name ?? d.run} · ${d.architecture ?? "Model"} · Dataset ${d.dataset_version ?? "—"}`}
        actions={d.has_report && <Button size="sm" variant="soft" onClick={() => onReport(d.run)}>Open Report</Button>}
      >
        <div className="flex flex-col gap-5">
          <LineChart
            title="Validation Dice & IoU"
            xLabel="Epoch"
            yLabel="Score"
            yDomain={[0, 1]}
            area
            height={210}
            series={[
              { name: "Val Dice", colour: "#7028E8", points: pts("val_dice_fg") },
              { name: "Val IoU", colour: "#38BDF8", points: pts("val_iou_fg") },
            ]}
          />
          <LineChart
            title="Training vs Validation Loss"
            xLabel="Epoch"
            yLabel="Loss"
            height={190}
            series={[
              { name: "Train Loss", colour: "#F3A53B", points: pts("train_loss") },
              { name: "Val Loss", colour: "#7028E8", points: pts("val_loss"), dashed: true },
            ]}
          />
        </div>
      </Section>

      <Section title="Experiment Metrics & Configuration">
        <KeyValue
          columns={2}
          items={[
            { label: "Run ID", value: d.run, mono: true },
            { label: "Best Epoch", value: d.best_epoch ?? "—" },
            { label: "Best Val Dice", value: formatNumber(d.best_metrics.val_dice_fg) },
            { label: "Best Val IoU", value: formatNumber(d.best_metrics.val_iou_fg) },
            { label: "Seed", value: d.seed ?? "—" },
            { label: "Split", value: d.split_id ?? "—" },
          ]}
        />
      </Section>
    </div>
  );
}

function NewJobDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { notify } = useToast();
  const configs = useConfigs();
  const models = useModels();
  const [kind, setKind] = useState<Job["kind"]>("train");
  const [config, setConfig] = useState("");
  const [configB, setConfigB] = useState("");
  const [seeds, setSeeds] = useState("20261121, 20261122");
  const [modelId, setModelId] = useState("");
  const [samples, setSamples] = useState(20);
  const [note, setNote] = useState("");
  const create = useAction((body: Record<string, unknown>) => api.post("/jobs", body, { schema: JobSchema }), [keys.jobs, keys.dashboard]);
  const valid = configs.data?.filter((c) => c.valid) ?? [];
  const seedList = seeds.split(/[\s,]+/).filter(Boolean).map(Number);
  const seedsOk = seedList.length > 0 && seedList.length <= 5 && seedList.every((s) => Number.isInteger(s) && s >= 0);
  const ready = kind === "train" ? !!config : kind === "compare" ? !!config && !!configB && config !== configB && seedsOk : !!modelId;

  const submit = () => {
    const body: Record<string, unknown> = { kind, note };
    if (kind === "train") body.config = config;
    if (kind === "compare") Object.assign(body, { configs: [config, configB], seeds: seedList });
    if (kind === "uncertainty") Object.assign(body, { model_id: modelId, samples });
    create.mutate(body, {
      onSuccess: () => {
        notify("Training job queued.");
        onClose();
      },
    });
  };

  return (
    <Dialog
      open={open}
      onClose={onClose}
      width="lg"
      title="Launch Training / Evaluation Job"
      description="Jobs execute sequentially on the GPU worker using validated repository YAML configurations."
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" busy={create.isPending} disabled={!ready} onClick={submit}>
            Queue Job
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-4">
        {create.error && <Notice tone="danger">{create.error instanceof ApiError ? create.error.userMessage : "Could not create job."}</Notice>}
        <Tabs label="Job type" value={kind} onChange={setKind} tabs={(["train", "compare", "uncertainty"] as const).map((id) => ({ id, label: KIND_LABEL[id] }))} />
        {kind !== "uncertainty" ? (
          <>
            <Field label={kind === "compare" ? "Primary Configuration" : "Hyperparameter Configuration"} htmlFor="cfg" hint="Schema-validated files from configs/.">
              <Select id="cfg" value={config} onChange={(e) => setConfig(e.target.value)}>
                <option value="">Choose configuration…</option>
                {valid.map((c) => (
                  <option key={c.path} value={c.path}>
                    {c.path} ({c.architecture}, {c.epochs} epochs)
                  </option>
                ))}
              </Select>
            </Field>
            {kind === "compare" && (
              <>
                <Field label="Secondary Configuration" htmlFor="cfgb">
                  <Select id="cfgb" value={configB} onChange={(e) => setConfigB(e.target.value)}>
                    <option value="">Choose configuration…</option>
                    {valid.map((c) => (
                      <option key={c.path} value={c.path}>
                        {c.path} ({c.architecture})
                      </option>
                    ))}
                  </Select>
                </Field>
                <Field label="Random Seeds" htmlFor="seeds" hint="1 to 5 comma-separated integers." error={seedsOk ? null : "Enter 1–5 whole numbers."}>
                  <Input id="seeds" value={seeds} onChange={(e) => setSeeds(e.target.value)} invalid={!seedsOk} />
                </Field>
              </>
            )}
          </>
        ) : (
          <div className="grid grid-cols-2 gap-4">
            <Field label="Registered Model" htmlFor="model">
              <Select id="model" value={modelId} onChange={(e) => setModelId(e.target.value)}>
                <option value="">Choose model…</option>
                {models.data?.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.version} ({m.status})
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="MC Dropout Samples" htmlFor="samples">
              <Input id="samples" type="number" min={2} max={50} value={samples} onChange={(e) => setSamples(Number(e.target.value))} />
            </Field>
          </div>
        )}
        <Field label="Run Notes" htmlFor="jnote" optional>
          <Textarea id="jnote" value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} />
        </Field>
      </div>
    </Dialog>
  );
}

function ReportDialog({ id, onClose }: { id: string | null; onClose: () => void }) {
  const report = useReport(id);
  const html = useMemo(() => {
    if (!report.data || !id) return "";
    const raw = marked.parse(report.data.markdown, { async: false }) as string;
    const clean = DOMPurify.sanitize(raw, { USE_PROFILES: { html: true } });
    return clean.replace(/src="(?!https?:|data:|\/)([^"]+\.png)"/g, (_, file: string) => `src="${API}/reports/asset?path=${encodeURIComponent(`${id}/${file}`)}"`);
  }, [report.data, id]);
  return (
    <Dialog open={!!id} onClose={onClose} width="lg" title="Experiment Report" description={id ?? undefined}>
      {report.isPending ? <Loading label="Loading report" /> : report.error ? <ErrorState error={report.error} /> : <div className="prose-report max-h-[65vh] overflow-y-auto" dangerouslySetInnerHTML={{ __html: html }} />}
    </Dialog>
  );
}
