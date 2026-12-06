import {
  ArrowRight,
  CheckCircle2,
  ClipboardCheck,
  Cpu,
  Database,
  Download,
  GitCompare,
  Play,
  RotateCcw,
  ShieldCheck,
  Sparkles,
  UploadCloud,
} from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useNavigate } from "react-router";
import { useAuth } from "@/auth/AuthProvider";
import { Page } from "@/components/AppShell";
import {
  Button,
  DataTable,
  Dialog,
  EmptyState,
  Field,
  KeyValue,
  Mono,
  Notice,
  PageHeader,
  ProgressBar,
  Section,
  StatusBadge,
  Tabs,
  Textarea,
  useToast,
} from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { formatDateTime, formatNumber, formatRelative } from "@/lib/format";
import { useAction, useJobs, useLearningQueue, useLifecycle, useModels } from "@/lib/queries";
import { JobSchema, LearningEntrySchema, type LearningEntry } from "@/lib/schemas";

const METHODS = [
  {
    id: "replay",
    label: "Fine-tuning with Experience Replay (Recommended)",
    detail: "Starts from the champion and mixes expert corrections with a replay sample of the original training data to mitigate catastrophic forgetting.",
  },
  {
    id: "finetune",
    label: "Incremental Fine-Tuning",
    detail: "Adapts champion weights on approved corrections only. Fastest turnaround, higher risk of forgetting on original data.",
  },
  {
    id: "full",
    label: "Full Retraining",
    detail: "Re-initializes and trains from scratch on original dataset plus curated corrections.",
  },
] as const;

type Filter = "all" | "queued" | "ineligible" | "superseded" | "withdrawn";
const LABEL: Record<Filter, string> = { all: "All", queued: "Queued", ineligible: "Not Eligible", superseded: "Superseded", withdrawn: "Withdrawn" };
const BADGE: Record<string, string> = { queued: "approved", ineligible: "rejected", superseded: "retired", withdrawn: "cancelled" };

export function LearningQueuePage() {
  const { can } = useAuth();
  const navigate = useNavigate();
  const { notify } = useToast();
  const queue = useLearningQueue();
  const jobs = useJobs();
  const models = useModels();

  const [filter, setFilter] = useState<Filter>("all");
  const [selected, setSelected] = useState<LearningEntry | null>(null);
  const [withdrawing, setWithdrawing] = useState<LearningEntry | null>(null);
  const [reason, setReason] = useState("");
  const [startOpen, setStartOpen] = useState(false);
  const [method, setMethod] = useState<(typeof METHODS)[number]["id"]>("replay");

  const withdraw = useAction(
    (v: { id: string; reason: string }) => api.post(`/learning-queue/${v.id}/withdraw`, { reason: v.reason }, { schema: LearningEntrySchema }),
    [["learning-queue"]],
  );
  const start = useAction((v: { method: string }) => api.post("/learning-runs", { method: v.method }, { schema: JobSchema }), [["jobs"]]);

  const items = queue.data?.items.filter((e) => filter === "all" || e.status === filter);
  const counts = queue.data?.counts ?? {};

  // Live pipeline telemetry from actual jobs & models
  const activeLearnJob = useMemo(
    () => (jobs.data ?? []).find((j) => (j.kind === "learn" || j.kind === "gates") && (j.status === "running" || j.status === "queued")) ?? (jobs.data ?? []).find((j) => j.kind === "learn"),
    [jobs.data],
  );
  const champion = useMemo(() => (models.data ?? []).find((m) => m.status === "active") ?? null, [models.data]);
  const latestChallenger = useMemo(
    () => (models.data ?? []).find((m) => ["candidate", "validated", "gates_failed", "approved"].includes(m.status)) ?? null,
    [models.data],
  );
  const challengerLife = useLifecycle(latestChallenger?.id ?? null);
  const latestGate = challengerLife.data?.latest_against_champion ?? null;
  const replayInfo = (challengerLife.data?.lineage as Record<string, unknown> | undefined)?.replay as Record<string, unknown> | null | undefined;

  // 8-stage visual incremental learning workflow matching Screen 10 & prompt
  const stages = [
    {
      num: 1,
      title: "Annotation Collection",
      sub: `${(counts.queued ?? 0) + (counts.ineligible ?? 0)} reviewed`,
      icon: <ClipboardCheck size={16} />,
      done: (counts.queued ?? 0) > 0,
    },
    {
      num: 2,
      title: "Annotation Validation",
      sub: `${counts.queued ?? 0} eligible`,
      icon: <CheckCircle2 size={16} />,
      done: (counts.queued ?? 0) > 0,
    },
    {
      num: 3,
      title: "Dataset Curation",
      sub: replayInfo ? `Replay ${String(replayInfo.buffer_size)} B-scans` : "Subject splits",
      icon: <Database size={16} />,
      done: (counts.queued ?? 0) > 0,
    },
    {
      num: 4,
      title: "Candidate Training",
      sub: activeLearnJob ? activeLearnJob.status : "Idle",
      icon: <Cpu size={16} />,
      done: !!latestChallenger || activeLearnJob?.status === "succeeded",
      active: activeLearnJob?.status === "running",
    },
    {
      num: 5,
      title: "Model Evaluation",
      sub: latestGate ? (latestGate.passed ? "Gates Passed" : "Gates Failed") : "Pending",
      icon: <Sparkles size={16} />,
      done: !!latestGate?.passed,
      active: !!latestChallenger && !latestGate,
    },
    {
      num: 6,
      title: "Champion vs Challenger",
      sub: latestChallenger ? `${latestChallenger.version}` : "Awaiting candidate",
      icon: <GitCompare size={16} />,
      done: !!latestGate?.passed,
    },
    {
      num: 7,
      title: "Human Approval",
      sub: latestChallenger?.status === "approved" ? "Approved" : "2-person gate",
      icon: <ShieldCheck size={16} />,
      done: latestChallenger?.status === "approved",
      active: latestChallenger?.status === "validated",
    },
    {
      num: 8,
      title: "Controlled Deployment",
      sub: champion ? champion.version : "Manual only",
      icon: <UploadCloud size={16} />,
      done: !!champion,
    },
  ];

  const downloadManifest = async () => {
    try {
      const manifest = await api.get("/learning-queue/manifest");
      const url = URL.createObjectURL(new Blob([JSON.stringify(manifest, null, 2)], { type: "application/json" }));
      const a = document.createElement("a");
      a.href = url;
      a.download = `dicnn-learning-manifest-${new Date().toISOString().slice(0, 10)}.json`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 10_000);
    } catch (err) {
      notify(err instanceof ApiError ? err.userMessage : "Export failed.", "danger");
    }
  };

  return (
    <Page wide>
      <PageHeader
        title="Learning Pipeline"
        description="Human-in-the-loop incremental learning workflow. Approved corrections pass eligibility validation, replay-buffered candidate training, catastrophic-forgetting gates, and two-person approval before manual deployment."
        actions={
          <>
            <Button variant="secondary" icon={<Download size={14} />} onClick={downloadManifest}>
              Export Manifest
            </Button>
            <Link to="/models">
              <Button variant="secondary" icon={<RotateCcw size={14} />}>
                Models &amp; Rollback
              </Button>
            </Link>
            {can("learning:manage") && (
              <Button variant="primary" icon={<Play size={14} />} disabled={!counts.queued} onClick={() => setStartOpen(true)}>
                Start Learning Run
              </Button>
            )}
          </>
        }
      />

      <div className="flex flex-col gap-6">
        {/* Visual 8-Stage Incremental Learning Workflow Stepper */}
        <Section title="Incremental Learning Workflow" description="No candidate model is ever deployed automatically without passing validation gates and human sign-off.">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {stages.map((st, idx) => (
              <div
                key={st.num}
                className={`relative flex items-start gap-3 rounded-xl border p-3.5 transition-all ${
                  st.active
                    ? "border-violet bg-lavender/65 ring-1 ring-violet/25"
                    : st.done
                      ? "border-ok/30 bg-ok-wash/35"
                      : "border-line bg-porcelain/60"
                }`}
              >
                <div
                  className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-xl ${
                    st.active ? "bg-violet text-white" : st.done ? "bg-ok text-white" : "bg-surface text-muted ring-1 ring-line"
                  }`}
                >
                  {st.icon}
                </div>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-1.5 text-[11px] font-bold text-muted">
                    <span>STAGE {st.num}</span>
                    {idx < stages.length - 1 && <ArrowRight size={11} className="text-faint" />}
                  </div>
                  <p className="mt-0.5 truncate text-xs font-bold text-ink">{st.title}</p>
                  <p className="mt-0.5 truncate text-[11px] text-muted">{st.sub}</p>
                </div>
              </div>
            ))}
          </div>
        </Section>

        {/* Incremental Learning Status + Catastrophic Forgetting / Champion vs Challenger Summary */}
        <div className="grid gap-6 lg:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]">
          <Section
            title="Incremental Learning Status"
            actions={activeLearnJob && <StatusBadge status={activeLearnJob.status} />}
          >
            {activeLearnJob ? (
              <div className="flex flex-col gap-4">
                <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
                  <span className="font-semibold text-ink">{activeLearnJob.message || "Incremental learning run"}</span>
                  <span className="tabular text-xs font-semibold text-violet">{Math.round(activeLearnJob.progress * 100)}%</span>
                </div>
                <ProgressBar value={activeLearnJob.status === "running" ? activeLearnJob.progress : activeLearnJob.status === "succeeded" ? 1 : 0} label="Incremental training progress" />
                <KeyValue
                  columns={2}
                  items={[
                    { label: "Job ID", value: activeLearnJob.id.slice(0, 14), mono: true },
                    { label: "Triggered by", value: activeLearnJob.created_by },
                    { label: "Started", value: formatDateTime(activeLearnJob.started_at) },
                    {
                      label: "Replay Buffer",
                      value: replayInfo ? `${String(replayInfo.buffer_size)} B-scans (${Math.round(Number(replayInfo.ratio) * 100)}%)` : "Configured per run",
                    },
                  ]}
                />
              </div>
            ) : (
              <p className="text-sm text-muted">
                No active incremental learning job. Once approved corrections accumulate in the queue, launch an experience-replay run to train a new candidate.
              </p>
            )}
          </Section>

          <Section
            title="Forgetting Guardrails &amp; Performance"
            actions={
              latestGate ? (
                <StatusBadge status={latestGate.passed ? "succeeded" : "failed"} label={latestGate.passed ? "Gates Passed" : "Gates Failed"} />
              ) : (
                <StatusBadge status="draft" label="No Candidate Evaluated" />
              )
            }
          >
            <KeyValue
              items={[
                { label: "Active Champion", value: champion ? `${champion.version} (Val Dice ${formatNumber(champion.metrics.val_dice_fg)})` : "None" },
                { label: "Latest Challenger", value: latestChallenger ? `${latestChallenger.version} (Val Dice ${formatNumber(latestChallenger.metrics.val_dice_fg)})` : "None" },
                {
                  label: "Catastrophic Forgetting Gate",
                  value: latestGate
                    ? latestGate.passed
                      ? "Within non-regression tolerance"
                      : "Regression detected — deployment blocked"
                    : "Awaiting gate evaluation",
                },
                {
                  label: "Approval Status",
                  value: latestChallenger ? latestChallenger.status : "—",
                },
              ]}
            />
          </Section>
        </div>

        {/* Learning Queue Table & Eligibility Criteria */}
        <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
          <Section title="Curated Learning Queue" flush>
            <div className="px-5 pt-2">
              <Tabs
                label="Queue status"
                value={filter}
                onChange={setFilter}
                tabs={(Object.keys(LABEL) as Filter[]).map((f) => ({
                  id: f,
                  label: LABEL[f],
                  badge: f !== "all" && counts[f] ? <span className="tabular text-xs text-muted">{counts[f]}</span> : undefined,
                }))}
              />
            </div>
            <DataTable
              caption="Learning queue entries"
              loading={queue.isPending}
              error={queue.error}
              onRetry={() => queue.refetch()}
              rows={items}
              rowKey={(e) => e.id}
              selectedKey={selected?.id ?? null}
              onRowClick={setSelected}
              empty={
                <div className="p-6">
                  <EmptyState title="No entries in this queue state">
                    Approved expert corrections are evaluated automatically against eligibility criteria and appear here.
                  </EmptyState>
                </div>
              }
              columns={[
                { key: "case", header: "Case Label", cell: (e) => <span className="font-semibold text-ink">{e.case_label}</span> },
                { key: "status", header: "Status", cell: (e) => <StatusBadge status={BADGE[e.status] ?? e.status} label={LABEL[e.status as Filter] ?? e.status} /> },
                {
                  key: "why",
                  header: "Validation Note",
                  cell: (e) => <span className="line-clamp-2 max-w-md text-xs text-ink-2">{e.reasons.join("; ") || e.events[e.events.length - 1]?.reason || "Meets all criteria"}</span>,
                },
                { key: "pseud", header: "Pseudonym", cell: (e) => <Mono className="text-violet">{String(e.provenance.subject_pseudonym ?? "—")}</Mono> },
                { key: "author", header: "Annotator", cell: (e) => e.author },
                { key: "when", header: "Evaluated", cell: (e) => formatRelative(e.created_at) },
              ]}
            />
          </Section>

          <div className="flex flex-col gap-6">
            <Section title="Eligibility Criteria">
              <ol className="flex list-decimal flex-col gap-1.5 pl-4 text-xs text-ink-2">
                {queue.data?.criteria.map((c) => <li key={c}>{c}</li>)}
              </ol>
              <p className="mt-3 text-xs text-muted">
                Dataset version and research-only provenance travel with every sample. Newer approved revisions supersede earlier ones automatically.
              </p>
            </Section>

            {selected && (
              <Section
                title={selected.case_label ?? selected.image_id}
                description={`Evaluated ${formatDateTime(selected.created_at)} · ${selected.criteria_version}`}
                actions={
                  can("learning:manage") &&
                  selected.status === "queued" && (
                    <Button size="sm" variant="danger" onClick={() => setWithdrawing(selected)}>
                      Withdraw
                    </Button>
                  )
                }
              >
                <div className="flex flex-col gap-4">
                  {selected.reasons.length > 0 && <Notice tone="warning" title="Ineligible">{selected.reasons.join("; ")}</Notice>}
                  <KeyValue
                    items={[
                      { label: "Annotation ID", value: selected.annotation_id.slice(0, 16), mono: true },
                      { label: "Review Status", value: <StatusBadge status={selected.annotation_status} /> },
                      { label: "Model Version", value: String(selected.provenance.model_version ?? "—"), mono: true },
                      { label: "Dataset", value: String(selected.provenance.dataset_version ?? selected.provenance.provenance_note ?? "—") },
                    ]}
                  />
                  <Button size="sm" variant="secondary" onClick={() => navigate(`/images/${selected.image_id}?annotation=${selected.annotation_id}&tab=annotation`)}>
                    Inspect in OCT Workspace
                  </Button>
                </div>
              </Section>
            )}
          </div>
        </div>
      </div>

      {/* Start Learning Run Modal */}
      <Dialog
        open={startOpen}
        onClose={() => setStartOpen(false)}
        title="Start Incremental Learning Run"
        description={`Trains one challenger candidate from the active champion using ${counts.queued ?? 0} queued expert corrections.`}
        footer={
          <>
            <Button onClick={() => setStartOpen(false)}>Cancel</Button>
            <Button
              variant="primary"
              busy={start.isPending}
              onClick={() =>
                start.mutate(
                  { method },
                  {
                    onSuccess: () => {
                      setStartOpen(false);
                      notify("Incremental learning job queued on GPU worker.");
                      navigate("/training");
                    },
                    onError: (err) => notify(err instanceof ApiError ? err.userMessage : "Could not queue learning run.", "danger"),
                  },
                )
              }
            >
              Queue Learning Run
            </Button>
          </>
        }
      >
        <fieldset className="flex flex-col gap-2.5">
          <legend className="mb-1 text-xs font-semibold text-ink">Incremental Strategy</legend>
          {METHODS.map((m) => (
            <label
              key={m.id}
              className={`flex cursor-pointer gap-3 rounded-xl border p-3.5 transition-colors ${
                method === m.id ? "border-violet bg-lavender/65" : "border-line hover:bg-porcelain"
              }`}
            >
              <input type="radio" name="method" className="mt-0.5 accent-violet" checked={method === m.id} onChange={() => setMethod(m.id)} />
              <span>
                <span className="block text-sm font-semibold text-ink">{m.label}</span>
                <span className="mt-0.5 block text-xs text-muted">{m.detail}</span>
              </span>
            </label>
          ))}
        </fieldset>
      </Dialog>

      {/* Withdraw Confirmation Modal */}
      <Dialog
        open={!!withdrawing}
        onClose={() => setWithdrawing(null)}
        title="Withdraw from Learning Queue"
        description="Entry remains in audit history with your reason. The approved annotation itself is unchanged."
        footer={
          <>
            <Button onClick={() => setWithdrawing(null)}>Cancel</Button>
            <Button
              variant="danger"
              busy={withdraw.isPending}
              disabled={reason.trim().length < 10}
              onClick={() =>
                withdrawing &&
                withdraw.mutate(
                  { id: withdrawing.id, reason: reason.trim() },
                  {
                    onSuccess: (e) => {
                      notify("Withdrawn from learning queue.");
                      setSelected(e);
                      setWithdrawing(null);
                      setReason("");
                    },
                    onError: (err) => notify(err instanceof ApiError ? err.userMessage : "Withdrawal failed.", "danger"),
                  },
                )
              }
            >
              Confirm Withdrawal
            </Button>
          </>
        }
      >
        <Field label="Reason for withdrawal" htmlFor="wreason" hint="Minimum 10 characters (e.g. consent withdrawn or provenance mismatch).">
          <Textarea id="wreason" data-autofocus value={reason} onChange={(e) => setReason(e.target.value)} maxLength={1000} />
        </Field>
      </Dialog>
    </Page>
  );
}
