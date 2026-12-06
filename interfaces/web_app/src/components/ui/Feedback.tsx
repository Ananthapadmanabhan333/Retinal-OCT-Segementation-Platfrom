import { AlertTriangle, CheckCircle2, Info, OctagonAlert } from "lucide-react";
import type { ReactNode } from "react";
import { ApiError } from "@/lib/api";

export function Spinner({ size = 16, className = "" }: { size?: number; className?: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" className={`animate-spin ${className}`} aria-hidden="true">
      <circle cx="8" cy="8" r="6.5" fill="none" stroke="currentColor" strokeOpacity="0.2" strokeWidth="2" />
      <path d="M14.5 8A6.5 6.5 0 0 0 8 1.5" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
    </svg>
  );
}

export function Loading({ label = "Loading" }: { label?: string }) {
  return (
    <div role="status" className="flex items-center gap-2.5 py-10 text-sm text-muted">
      <Spinner className="text-violet" />
      <span>{label}…</span>
    </div>
  );
}

export function Skeleton({ className = "" }: { className?: string }) {
  return <div aria-hidden="true" className={`animate-pulse rounded-lg bg-wash ${className}`} />;
}

type Tone = "info" | "warning" | "danger" | "success";
const TONES: Record<Tone, { box: string; icon: ReactNode }> = {
  info: { box: "border-violet/20 bg-lavender/70 text-ink", icon: <Info size={16} className="text-violet" /> },
  warning: { box: "border-amber/30 bg-amber-wash text-ink", icon: <AlertTriangle size={16} className="text-amber" /> },
  danger: { box: "border-danger/30 bg-danger-wash text-ink", icon: <OctagonAlert size={16} className="text-danger" /> },
  success: { box: "border-ok/30 bg-ok-wash text-ink", icon: <CheckCircle2 size={16} className="text-ok" /> },
};

export function Notice({ tone = "info", title, children, action, className = "" }: {
  tone?: Tone;
  title?: ReactNode;
  children?: ReactNode;
  action?: ReactNode;
  className?: string;
}) {
  const t = TONES[tone];
  return (
    <div role={tone === "danger" ? "alert" : "status"} className={`flex gap-3 rounded-xl border px-4 py-3 text-sm ${t.box} ${className}`}>
      <span className="mt-0.5 shrink-0">{t.icon}</span>
      <div className="min-w-0 flex-1">
        {title && <p className="font-semibold text-ink">{title}</p>}
        {children && <div className={title ? "mt-0.5 text-ink-2" : ""}>{children}</div>}
      </div>
      {action && <div className="shrink-0 self-center">{action}</div>}
    </div>
  );
}

export function ErrorState({ error, onRetry, title = "This could not be loaded" }: { error: unknown; onRetry?: () => void; title?: string }) {
  const message = error instanceof ApiError ? error.userMessage : error instanceof Error ? error.message : "Unknown error.";
  return (
    <Notice
      tone="danger"
      title={title}
      action={
        onRetry && (
          <button
            type="button"
            onClick={onRetry}
            className="cursor-pointer rounded-lg border border-danger/35 bg-surface px-3 py-1.5 text-xs font-semibold text-danger transition-colors hover:bg-danger-wash"
          >
            Try again
          </button>
        )
      }
    >
      {message}
    </Notice>
  );
}

export function EmptyState({ title, children, action, icon }: { title: string; children?: ReactNode; action?: ReactNode; icon?: ReactNode }) {
  return (
    <div className="flex flex-col items-start gap-2 rounded-xl border border-dashed border-line-strong bg-porcelain/70 px-6 py-8">
      {icon && <div className="mb-1 flex h-10 w-10 items-center justify-center rounded-xl bg-lavender text-violet">{icon}</div>}
      <p className="font-semibold text-ink">{title}</p>
      {children && <div className="max-w-prose text-sm text-muted">{children}</div>}
      {action && <div className="mt-2">{action}</div>}
    </div>
  );
}

export function ProgressBar({ value, label, tone = "violet" }: { value: number | null; label?: string; tone?: "teal" | "violet" | "amber" | "ok" }) {
  const pct = value === null ? null : Math.max(0, Math.min(1, value)) * 100;
  const barColor =
    tone === "amber"
      ? "bg-amber-bright"
      : tone === "ok"
        ? "bg-ok"
        : "bg-gradient-to-r from-violet to-accent";
  return (
    <div className="w-full">
      <div
        role="progressbar"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={pct === null ? undefined : Math.round(pct)}
        className="h-2 w-full overflow-hidden rounded-full bg-wash"
      >
        <div
          className={`h-full rounded-full ${barColor} ${pct === null ? "w-1/3 animate-pulse" : "transition-[width] duration-300"}`}
          style={pct === null ? undefined : { width: `${pct}%` }}
        />
      </div>
    </div>
  );
}

const STATUS: Record<string, { dot: string; bg: string; text: string; label?: string }> = {
  draft: { dot: "bg-faint", bg: "bg-wash", text: "text-ink-2", label: "Draft" },
  submitted: { dot: "bg-amber", bg: "bg-amber-wash", text: "text-amber", label: "Awaiting review" },
  approved: { dot: "bg-ok", bg: "bg-ok-wash", text: "text-ok", label: "Approved" },
  rejected: { dot: "bg-danger", bg: "bg-danger-wash", text: "text-danger", label: "Changes requested" },
  active: { dot: "bg-ok", bg: "bg-ok-wash", text: "text-ok", label: "Active" },
  registered: { dot: "bg-accent", bg: "bg-lavender", text: "text-violet", label: "Registered" },
  candidate: { dot: "bg-amber", bg: "bg-amber-wash", text: "text-amber", label: "Candidate" },
  retired: { dot: "bg-faint", bg: "bg-wash", text: "text-muted", label: "Archived" },
  queued: { dot: "bg-amber", bg: "bg-amber-wash", text: "text-amber", label: "Queued" },
  running: { dot: "bg-violet animate-pulse", bg: "bg-lavender", text: "text-violet", label: "Running" },
  succeeded: { dot: "bg-ok", bg: "bg-ok-wash", text: "text-ok", label: "Completed" },
  failed: { dot: "bg-danger", bg: "bg-danger-wash", text: "text-danger", label: "Failed" },
  cancelled: { dot: "bg-faint", bg: "bg-wash", text: "text-muted", label: "Cancelled" },
  complete: { dot: "bg-ok", bg: "bg-ok-wash", text: "text-ok", label: "Completed" },
  completed: { dot: "bg-ok", bg: "bg-ok-wash", text: "text-ok", label: "Completed" },
  stopped: { dot: "bg-faint", bg: "bg-wash", text: "text-muted", label: "Stopped" },
  locked: { dot: "bg-danger", bg: "bg-danger-wash", text: "text-danger", label: "Locked" },
  inactive: { dot: "bg-faint", bg: "bg-wash", text: "text-muted", label: "Deactivated" },
};

export function StatusBadge({ status, label }: { status: string; label?: string }) {
  const s = STATUS[status] ?? { dot: "bg-faint", bg: "bg-wash", text: "text-ink-2" };
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-semibold whitespace-nowrap ${s.bg} ${s.text}`}>
      <span className={`h-1.5 w-1.5 shrink-0 rounded-full ${s.dot}`} aria-hidden="true" />
      {label ?? s.label ?? status}
    </span>
  );
}
