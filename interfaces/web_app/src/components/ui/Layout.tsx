import { ChevronRight } from "lucide-react";
import { motion } from "framer-motion";
import { useId, useRef, type KeyboardEvent, type ReactNode } from "react";
import { Link } from "react-router";

export function Breadcrumbs({ items }: { items: { label: string; to?: string }[] }) {
  return (
    <nav aria-label="Breadcrumb" className="mb-2 flex items-center gap-1.5 text-xs font-medium text-muted">
      {items.map((item, i) => (
        <span key={i} className="inline-flex items-center gap-1.5">
          {i > 0 && <ChevronRight size={13} className="text-faint" aria-hidden="true" />}
          {item.to ? (
            <Link to={item.to} className="transition-colors hover:text-violet">
              {item.label}
            </Link>
          ) : (
            <span className="text-ink-2">{item.label}</span>
          )}
        </span>
      ))}
    </nav>
  );
}

export function PageHeader({ title, description, actions, meta, breadcrumbs }: {
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  meta?: ReactNode;
  breadcrumbs?: { label: string; to?: string }[];
}) {
  return (
    <header className="flex flex-wrap items-end justify-between gap-4 pb-6">
      <div className="min-w-0">
        {breadcrumbs && breadcrumbs.length > 0 && <Breadcrumbs items={breadcrumbs} />}
        <h1 className="text-[22px] font-bold tracking-tight text-ink">{title}</h1>
        {description && <p className="mt-1 max-w-[74ch] text-sm text-muted">{description}</p>}
        {meta && <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted">{meta}</div>}
      </div>
      {actions && <div className="flex shrink-0 flex-wrap items-center gap-2.5">{actions}</div>}
    </header>
  );
}

/** Elevated rounded DICNN surface card with optional header and flush body. */
export function Section({ title, description, actions, children, className = "", flush = false }: {
  title?: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
  flush?: boolean;
}) {
  return (
    <section className={`dicnn-card overflow-hidden ${className}`}>
      {(title || actions) && (
        <div className="flex items-start justify-between gap-4 border-b border-line px-5 py-4">
          <div className="min-w-0">
            {title && <h2 className="text-[15px] font-semibold text-ink">{title}</h2>}
            {description && <p className="mt-0.5 text-xs text-muted">{description}</p>}
          </div>
          {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
        </div>
      )}
      <div className={flush ? "" : "px-5 py-4"}>{children}</div>
    </section>
  );
}

/** KPI summary card matching DICNN Dashboard and Dataset Overview cards. */
export function MetricCard({
  label,
  value,
  sublabel,
  icon,
  tone = "violet",
  to,
}: {
  label: string;
  value: ReactNode;
  sublabel?: ReactNode;
  icon: ReactNode;
  tone?: "violet" | "ok" | "amber" | "accent";
  to?: string;
}) {
  const iconTone = {
    violet: "bg-lavender text-violet",
    accent: "bg-[#EFEAFF] text-accent",
    ok: "bg-ok-wash text-ok",
    amber: "bg-amber-wash text-amber",
  }[tone];

  const inner = (
    <motion.div
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.22 }}
      className={`dicnn-card flex items-center gap-4 px-5 py-4 transition-all duration-150 ${
        to ? "cursor-pointer hover:-translate-y-0.5 hover:border-violet/30 hover:shadow-[var(--shadow-card-hover)]" : ""
      }`}
    >
      <div className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-xl ${iconTone}`}>{icon}</div>
      <div className="min-w-0 flex-1">
        <div className="tabular text-2xl leading-tight font-bold tracking-tight text-ink">{value}</div>
        <div className="mt-0.5 truncate text-xs font-medium text-muted">{label}</div>
        {sublabel && <div className="mt-0.5 truncate text-[11px] text-faint">{sublabel}</div>}
      </div>
    </motion.div>
  );

  return to ? <Link to={to} className="block">{inner}</Link> : inner;
}

export function KeyValue({ items, dark = false, columns = 1 }: {
  items: { label: ReactNode; value: ReactNode; mono?: boolean }[];
  dark?: boolean;
  columns?: 1 | 2;
}) {
  return (
    <dl className={`grid gap-x-6 gap-y-2.5 ${columns === 2 ? "sm:grid-cols-2" : ""}`}>
      {items.map((item, i) => (
        <div key={i} className="grid grid-cols-[minmax(7.5rem,42%)_1fr] gap-3 text-sm">
          <dt className={dark ? "text-viewer-muted" : "text-muted"}>{item.label}</dt>
          <dd className={`min-w-0 break-words ${item.mono ? "font-mono text-xs leading-5" : "tabular font-medium"} ${dark ? "text-viewer-text" : "text-ink"}`}>
            {item.value}
          </dd>
        </div>
      ))}
    </dl>
  );
}

export function Stat({ label, value, hint, tone }: { label: string; value: ReactNode; hint?: ReactNode; tone?: "amber" | "teal" | "violet" }) {
  return (
    <div className="flex flex-col gap-1">
      <span className="text-xs font-medium text-muted">{label}</span>
      <span
        className={`tabular text-2xl leading-none font-bold ${
          tone === "amber" ? "text-amber" : tone === "teal" || tone === "violet" ? "text-violet" : "text-ink"
        }`}
      >
        {value}
      </span>
      {hint && <span className="text-xs text-muted">{hint}</span>}
    </div>
  );
}

/** Accessible tabs (roving focus with arrow keys) styled with DICNN violet active indicator. */
export function Tabs<T extends string>({ tabs, value, onChange, dark = false, label, wrap = false }: {
  tabs: { id: T; label: ReactNode; badge?: ReactNode }[];
  value: T;
  onChange: (id: T) => void;
  dark?: boolean;
  label: string;
  wrap?: boolean;
}) {
  const base = useId();
  const refs = useRef<(HTMLButtonElement | null)[]>([]);
  const onKey = (e: KeyboardEvent, index: number) => {
    const delta = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    if (!delta) return;
    e.preventDefault();
    const next = (index + delta + tabs.length) % tabs.length;
    onChange(tabs[next]!.id);
    refs.current[next]?.focus();
  };
  return (
    <div
      role="tablist"
      aria-label={label}
      className={`no-scrollbar flex gap-1 border-b ${wrap ? "flex-wrap" : "overflow-x-auto"} ${dark ? "border-viewer-line" : "border-line"}`}
    >
      {tabs.map((tab, i) => {
        const selected = tab.id === value;
        return (
          <button
            key={tab.id}
            ref={(el) => {
              refs.current[i] = el;
            }}
            id={`${base}-${tab.id}`}
            role="tab"
            type="button"
            aria-selected={selected}
            tabIndex={selected ? 0 : -1}
            onClick={() => onChange(tab.id)}
            onKeyDown={(e) => onKey(e, i)}
            className={`relative -mb-px inline-flex shrink-0 cursor-pointer items-center gap-1.5 border-b-2 px-3 py-2.5 text-sm font-medium whitespace-nowrap transition-colors ${
              selected
                ? dark
                  ? "border-accent text-white"
                  : "border-violet text-violet"
                : dark
                  ? "border-transparent text-viewer-muted hover:text-viewer-text"
                  : "border-transparent text-muted hover:text-ink"
            }`}
          >
            {tab.label}
            {tab.badge}
          </button>
        );
      })}
    </div>
  );
}

export function Mono({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <span className={`font-mono text-xs ${className}`}>{children}</span>;
}
