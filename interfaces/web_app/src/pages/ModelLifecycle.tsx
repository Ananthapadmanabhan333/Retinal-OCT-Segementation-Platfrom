import { useState } from "react";
import { useAuth } from "@/auth/AuthProvider";
import {
  Button,
  Checkbox,
  DataTable,
  Dialog,
  ErrorState,
  Field,
  KeyValue,
  Mono,
  Notice,
  Section,
  Skeleton,
  StatusBadge,
  Textarea,
  useToast,
} from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { formatDateTime, formatNumber } from "@/lib/format";
import { keys, useAction, useLifecycle } from "@/lib/queries";
import { JobSchema, ModelSchema, type GateSummary, type Lifecycle } from "@/lib/schemas";

/** Badge colour key and label per lifecycle status (ADR-0020). */
export const MODEL_STATUS: Record<string, { badge: string; label: string }> = {
  registered: { badge: "registered", label: "Registered" },
  candidate: { badge: "candidate", label: "Candidate" },
  validated: { badge: "registered", label: "Gates Passed" },
  gates_failed: { badge: "failed", label: "Gates Failed" },
  approved: { badge: "approved", label: "Approved" },
  rejected: { badge: "failed", label: "Rejected" },
  active: { badge: "active", label: "Champion (Active)" },
  superseded: { badge: "retired", label: "Archived" },
  retired: { badge: "retired", label: "Retired" },
};

const METHOD: Record<string, string> = {
  full: "Full retraining",
  finetune: "Incremental fine-tuning",
  replay: "Fine-tuning with experience replay",
  base: "Base model",
};

const EVENT: Record<string, string> = {
  registered: "Registered",
  gates_passed: "Gates passed",
  gates_failed: "Gates not passed",
  approved: "Approved",
  rejected: "Rejected",
  activated: "Activated",
  rolled_back: "Rolled back to",
  superseded: "Superseded",
  retired: "Retired",
};

type Action = "approve" | "reject" | "activate" | "rollback" | "retire";
const ACTION: Record<Action, { title: string; button: string; tone: "primary" | "danger"; done: string; description: string }> = {
  approve: {
    title: "Approve Challenger Model",
    button: "Approve Model",
    tone: "primary",
    done: "Model approved. It remains inactive until explicitly activated.",
    description: "Two-person governance approval. Approval does not deploy the model automatically and is not a clinical sign-off.",
  },
  reject: {
    title: "Reject Model",
    button: "Reject",
    tone: "danger",
    done: "Model rejected and retained in audit history.",
    description: "Rejected models cannot be approved or deployed.",
  },
  activate: {
    title: "Deploy as Champion",
    button: "Deploy Champion",
    tone: "primary",
    done: "Model deployed as active champion.",
    description: "New OCT segmentations will use this model. The previous champion is archived and available for immediate rollback.",
  },
  rollback: {
    title: "Rollback to Previous Champion",
    button: "Confirm Rollback",
    tone: "danger",
    done: "Rolled back. This model is active again.",
    description: "Re-activates a previously approved champion and supersedes the current active model.",
  },
  retire: {
    title: "Retire Model",
    button: "Retire",
    tone: "danger",
    done: "Model retired.",
    description: "Retired models cannot be re-activated, while existing predictions stay preserved.",
  },
};

function Steps({ life }: { life: Lifecycle }) {
  const s = life.model.status;
  const gated = life.latest_against_champion?.passed ?? false;
  const steps: { label: string; state: "done" | "current" | "blocked" | "todo" }[] = [
    { label: "Candidate Registered", state: "done" },
    { label: "Validation Gates", state: gated || ["approved", "active", "superseded"].includes(s) ? "done" : s === "gates_failed" ? "blocked" : "current" },
    { label: "Second-Person Approval", state: ["approved", "active", "superseded"].includes(s) ? "done" : s === "rejected" ? "blocked" : gated ? "current" : "todo" },
    { label: "Controlled Deployment", state: s === "active" || life.was_active ? "done" : s === "approved" ? "current" : "todo" },
  ];
  const cls = {
    done: "border-ok bg-ok-wash/50 text-ok",
    current: "border-violet bg-lavender/70 text-violet",
    blocked: "border-danger bg-danger-wash/70 text-danger",
    todo: "border-line bg-porcelain text-muted",
  };
  return (
    <ol className="grid grid-cols-2 gap-3 md:grid-cols-4" aria-label="Model governance lifecycle">
      {steps.map((st, i) => (
        <li key={st.label} className={`rounded-xl border-l-4 px-3.5 py-2.5 text-xs ${cls[st.state]}`}>
          <span className="tabular mr-1.5 font-bold">0{i + 1}</span>
          <span className="font-semibold text-ink">{st.label}</span>
          <span className="mt-0.5 block font-medium capitalize">
            {{ done: "Completed", current: "Next step", blocked: "Blocked", todo: "Pending" }[st.state]}
          </span>
        </li>
      ))}
    </ol>
  );
}

function Comparison({ report, champion, challenger }: { report: GateSummary; champion: string; challenger: string }) {
  const summary = (report.summary ?? {}) as Record<string, Record<string, Record<string, number>> | null>;
  const rows: { set: string; who: string; version: string; m: Record<string, number> }[] = [];
  for (const [set, label] of [
    ["gate_set", "Gate Set (Original Data)"],
    ["holdout", "Correction Holdout (New Samples)"],
  ] as const) {
    const block = summary[set];
    if (!block) continue;
    rows.push({ set: label, who: "Champion", version: champion, m: block.champion ?? {} });
    rows.push({ set: label, who: "Challenger", version: challenger, m: block.challenger ?? {} });
  }
  if (!rows.length) return <p className="text-xs text-muted">No summary metrics attached to this gate report.</p>;
  return (
    <div className="overflow-hidden rounded-xl border border-line">
      <DataTable
        caption="Champion and challenger comparison"
        rows={rows}
        rowKey={(r) => `${r.set}-${r.who}`}
        columns={[
          { key: "set", header: "Evaluation Set", cell: (r) => r.set },
          { key: "who", header: "Role", cell: (r) => <span className="font-semibold text-ink">{r.who}</span> },
          { key: "v", header: "Version", cell: (r) => <Mono className="text-violet">{r.version}</Mono> },
          { key: "n", header: "Images", align: "right", cell: (r) => r.m.n_images ?? "—" },
          { key: "d", header: "Foreground Dice", align: "right", cell: (r) => formatNumber(r.m.dice_fg) },
          { key: "e", header: "Calibration (ECE)", align: "right", cell: (r) => formatNumber(r.m.ece) },
        ]}
      />
    </div>
  );
}

export function ModelDetail({ modelId, onClose }: { modelId: string; onClose: () => void }) {
  const { can } = useAuth();
  const { notify } = useToast();
  const life = useLifecycle(modelId);
  const [action, setAction] = useState<Action | null>(null);
  const [statement, setStatement] = useState("");
  const [ack, setAck] = useState(false);
  const invalidate = [keys.models, keys.lifecycle(modelId), keys.dashboard];
  const decide = useAction(
    (v: { action: Action; statement: string; ack: boolean }) =>
      api.post(
        `/models/${modelId}/${v.action}`,
        v.action === "approve" ? { statement: v.statement, acknowledge_policy: v.ack } : { statement: v.statement },
        { schema: ModelSchema },
      ),
    invalidate,
  );
  const gates = useAction(() => api.post(`/models/${modelId}/gates`, {}, { schema: JobSchema }), [keys.jobs, keys.lifecycle(modelId)]);

  if (life.isPending) return <Section title="Model Governance"><Skeleton className="h-44" /></Section>;
  if (life.error || !life.data) return <Section title="Model Governance"><ErrorState error={life.error} onRetry={() => life.refetch()} /></Section>;
  const d = life.data;
  const m = d.model;
  const lin = d.lineage as Record<string, unknown>;
  const report = d.latest_against_champion;
  const isChallenger = ["registered", "candidate", "validated", "gates_failed"].includes(m.status);
  const canApprove = can("model:approve") && isChallenger && d.approval_blockers.length === 0;
  const policyPending = report ? report.policy_status !== "agreed" : true;
  const close = () => {
    setAction(null);
    setStatement("");
    setAck(false);
  };
  const recipe = lin.recipe as Record<string, unknown> | undefined;
  const replay = lin.replay as Record<string, unknown> | null | undefined;

  return (
    <Section
      title={`Governance & Lineage — ${m.version}`}
      description={`${METHOD[m.method ?? ""] ?? "Trained run"}${m.simulated ? " (simulated corrections)" : ""} · Registered ${formatDateTime(m.registered_at)}`}
      actions={
        <div className="flex flex-wrap justify-end gap-2">
          {can("model:manage") && isChallenger && d.champion && !d.is_champion && (
            <Button
              size="sm"
              variant="soft"
              busy={gates.isPending}
              onClick={() =>
                gates.mutate(undefined, {
                  onSuccess: () => notify("Validation gate run queued on GPU worker."),
                  onError: (e) => notify(e instanceof ApiError ? e.userMessage : "Could not queue gates.", "danger"),
                })
              }
            >
              Run Validation Gates
            </Button>
          )}
          {canApprove && (
            <Button size="sm" variant="primary" onClick={() => setAction("approve")}>
              Approve Deployment
            </Button>
          )}
          {can("model:approve") && isChallenger && (
            <Button size="sm" variant="danger" onClick={() => setAction("reject")}>
              Reject
            </Button>
          )}
          {can("model:manage") && m.status === "approved" && (
            <Button size="sm" variant="primary" onClick={() => setAction("activate")}>
              Activate Champion
            </Button>
          )}
          {can("model:manage") && d.was_active && m.status === "superseded" && (
            <Button size="sm" variant="danger" onClick={() => setAction("rollback")}>
              Rollback to Model
            </Button>
          )}
          {can("model:manage") && !["active", "retired"].includes(m.status) && (
            <Button size="sm" variant="ghost" onClick={() => setAction("retire")}>
              Retire
            </Button>
          )}
          <Button size="sm" variant="secondary" onClick={onClose}>
            Close
          </Button>
        </div>
      }
    >
      <div className="flex flex-col gap-6">
        {isChallenger && <Steps life={d} />}
        {isChallenger && d.approval_blockers.length > 0 && (
          <Notice tone="warning" title="Approval blocked until criteria are satisfied">
            {d.approval_blockers.join("; ")}.
          </Notice>
        )}

        {report ? (
          <div className="flex flex-col gap-4">
            <div>
              <h3 className="text-sm font-semibold text-ink">Champion vs Challenger Gate Evaluation</h3>
              <p className="mt-0.5 text-xs text-muted">
                Evaluated against {d.champion?.version} on {formatDateTime(report.created_at)} · Gate-set uses: {report.gate_set_uses}
              </p>
            </div>
            <Comparison report={report} champion={d.champion?.version ?? "champion"} challenger={m.version} />
            {policyPending && (
              <Notice tone="warning" title={`Gate policy ${report.policy_version} (${report.policy_status})`}>
                {report.policy_note || "Thresholds are research engineering guardrails, not clinically agreed limits."}
              </Notice>
            )}
            <div className="overflow-hidden rounded-xl border border-line">
              <DataTable
                caption="Validation gates"
                rows={report.gates}
                rowKey={(g) => g.key}
                columns={[
                  { key: "t", header: "Validation Gate", cell: (g) => <span className="font-semibold text-ink">{g.title}</span> },
                  {
                    key: "r",
                    header: "Outcome",
                    cell: (g) => (
                      <StatusBadge
                        status={g.passed ? "succeeded" : g.evaluable ? "failed" : "stopped"}
                        label={g.passed ? "Passed" : g.evaluable ? "Failed" : "Not evaluable"}
                      />
                    ),
                  },
                  { key: "d", header: "Detail", cell: (g) => <span className="text-ink-2">{g.detail}</span> },
                ]}
              />
            </div>
          </div>
        ) : (
          isChallenger && d.champion && <p className="text-xs text-muted">No validation gate evaluation run against the current champion yet.</p>
        )}

        <div className="grid gap-6 lg:grid-cols-2">
          <div className="rounded-xl border border-line bg-porcelain/50 p-4">
            <h3 className="mb-3 text-sm font-semibold text-ink">Training Lineage &amp; Replay</h3>
            <KeyValue
              items={[
                { label: "Parent model", value: d.parent ? d.parent.version : "Base training config", mono: !!d.parent },
                { label: "Method", value: METHOD[String(lin.method ?? "")] ?? "—" },
                { label: "Dataset & split", value: `${m.dataset_version} · ${m.split_id ?? "—"}` },
                {
                  label: "Corrections used",
                  value: Array.isArray(lin.queue_entries_train)
                    ? `${lin.queue_entries_train.length} train / ${(lin.queue_entries_holdout as unknown[] | undefined)?.length ?? 0} holdout`
                    : "—",
                },
                {
                  label: "Replay buffer",
                  value: replay ? `${String(replay.buffer_size)} B-scans (${Math.round(Number(replay.ratio) * 100)}% per batch)` : "None",
                },
                { label: "Recipe", value: recipe ? `lr ${String(recipe.learning_rate)}, max ${String(recipe.max_epochs)} epochs` : "—" },
                { label: "Requested by", value: d.requested_by ?? "—" },
                { label: "Weights SHA-256", value: m.weights_sha256.slice(0, 24), mono: true },
              ]}
            />
          </div>
          <div className="rounded-xl border border-line bg-porcelain/50 p-4">
            <h3 className="mb-3 text-sm font-semibold text-ink">Lifecycle Audit Trail</h3>
            <ol className="flex flex-col gap-2.5 border-l-2 border-line pl-3.5 text-xs">
              {d.events.map((e) => (
                <li key={e.seq} className="relative">
                  <span className="absolute top-1 -left-[19px] h-2 w-2 rounded-full bg-violet ring-2 ring-surface" />
                  <span className="font-semibold text-ink">{EVENT[e.event] ?? e.event}</span>
                  <span className="text-muted"> · {e.actor} · {formatDateTime(e.at)}</span>
                  {e.statement && <p className="mt-0.5 text-ink-2">{e.statement}</p>}
                </li>
              ))}
            </ol>
          </div>
        </div>
      </div>

      <Dialog
        open={!!action}
        onClose={close}
        title={action ? ACTION[action].title : ""}
        description={action ? ACTION[action].description : ""}
        footer={
          <>
            <Button onClick={close}>Cancel</Button>
            <Button
              variant={action ? ACTION[action].tone : "primary"}
              busy={decide.isPending}
              disabled={statement.trim().length < 10 || (action === "approve" && policyPending && !ack)}
              onClick={() =>
                action &&
                decide.mutate(
                  { action, statement: statement.trim(), ack },
                  {
                    onSuccess: () => {
                      notify(ACTION[action].done);
                      close();
                    },
                    onError: (e) => notify(e instanceof ApiError ? e.userMessage : "Governance action failed.", "danger"),
                  },
                )
              }
            >
              {action ? ACTION[action].button : ""}
            </Button>
          </>
        }
      >
        <div className="flex flex-col gap-4">
          <Field label="Governance statement" htmlFor="model-statement" hint="Recorded immutably with your identity in the audit chain (min. 10 characters).">
            <Textarea id="model-statement" data-autofocus value={statement} onChange={(e) => setStatement(e.target.value)} maxLength={2000} />
          </Field>
          {action === "approve" && policyPending && (
            <Checkbox
              checked={ack}
              onChange={(e) => setAck(e.target.checked)}
              label={
                report
                  ? `I acknowledge gate policy ${report.policy_version} (${report.policy_status}) uses research thresholds, not clinical sign-off.`
                  : "I acknowledge no champion existed for gate comparison."
              }
            />
          )}
        </div>
      </Dialog>
    </Section>
  );
}
