import { useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  Bell,
  Cpu,
  Database,
  HardDrive,
  KeyRound,
  Plug,
  Settings as SettingsIcon,
  Shield,
  ShieldCheck,
} from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { Link } from "react-router";
import { useAuth } from "@/auth/AuthProvider";
import { Page } from "@/components/AppShell";
import {
  Button,
  Checkbox,
  DataTable,
  Dialog,
  ErrorState,
  Field,
  Input,
  KeyValue,
  Notice,
  PageHeader,
  Section,
  Select,
  Skeleton,
  Slider,
  StatusBadge,
  Switch,
  useToast,
} from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { formatDate, formatDateTime, formatRelative, ROLE_LABELS } from "@/lib/format";
import { keys, useAction, useCompute, useModels, useOperations, useSystemSettings, useTokens } from "@/lib/queries";
import { TokenSchema } from "@/lib/schemas";
import { EnrolStep } from "./LoginPage";

type NavId = "general" | "security" | "storage" | "governance" | "integrations" | "health";

const NAV_ITEMS: { id: NavId; label: string; icon: ReactNode }[] = [
  { id: "general", label: "General", icon: <SettingsIcon size={15} /> },
  { id: "security", label: "Security & Access", icon: <Shield size={15} /> },
  { id: "storage", label: "Data & Storage", icon: <HardDrive size={15} /> },
  { id: "governance", label: "Model Governance", icon: <ShieldCheck size={15} /> },
  { id: "integrations", label: "Integrations & Tokens", icon: <Plug size={15} /> },
  { id: "health", label: "System Health", icon: <Activity size={15} /> },
];

/** Screen 12: 3-column Settings & System Configuration matching the DICNN reference image. */
export function SettingsPage() {
  const { can } = useAuth();
  const [section, setSection] = useState<NavId>("general");

  return (
    <Page wide>
      <PageHeader
        title="Settings & System Configuration"
        description="Configure workspace defaults, authentication security, API access tokens, model governance policies, and inspect live platform health."
      />

      <div className="grid items-start gap-6 lg:grid-cols-[220px_minmax(0,1fr)] xl:grid-cols-[220px_minmax(0,1fr)_310px]">
        {/* Left Settings Sub-Nav Rail */}
        <nav aria-label="Settings sections" className="dicnn-card flex flex-row gap-1 overflow-x-auto p-2 lg:flex-col">
          {NAV_ITEMS.map((item) => {
            const active = section === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setSection(item.id)}
                className={`flex shrink-0 cursor-pointer items-center gap-2.5 rounded-xl px-3 py-2.5 text-left text-xs font-semibold transition-all ${
                  active ? "bg-lavender text-violet" : "text-ink-2 hover:bg-porcelain hover:text-ink"
                }`}
              >
                <span className={active ? "text-violet" : "text-muted"}>{item.icon}</span>
                {item.label}
              </button>
            );
          })}
        </nav>

        {/* Center Configuration Panel */}
        <div className="min-w-0">
          {section === "general" && <GeneralSection />}
          {section === "security" && <SecuritySection />}
          {section === "storage" && <StorageSection />}
          {section === "governance" && <GovernanceSection />}
          {section === "integrations" && <IntegrationsSection />}
          {section === "health" && <HealthDetailSection canOps={can("job:read")} />}
        </div>

        {/* Right Live System Health Card matching Screen 12 */}
        <aside className="lg:col-span-2 xl:col-span-1">
          <SystemHealthRail canOps={can("job:read")} />
        </aside>
      </div>
    </Page>
  );
}

function GeneralSection() {
  const { me } = useAuth();
  const qc = useQueryClient();
  const { notify } = useToast();
  const models = useModels();
  const p = me?.preferences ?? {};
  const [prefs, setPrefs] = useState({
    overlay_opacity: typeof p.overlay_opacity === "number" ? p.overlay_opacity : 0.35,
    uncertainty_opacity: typeof p.uncertainty_opacity === "number" ? p.uncertainty_opacity : 0.6,
    colormap: p.colormap === "viridis" ? "viridis" : "magma",
    show_outline: p.show_outline !== false,
    default_view: typeof p.default_view === "string" ? p.default_view : "segmentation",
    auto_save_notice: p.auto_save_notice !== false,
  });
  const save = useAction(() => api.put("/me/preferences", { prefs }), [keys.me]);
  const activeChampion = models.data?.find((m) => m.status === "active");

  return (
    <Section title="General Settings" description="Personal viewer defaults and workspace preferences applied across OCT scans.">
      <div className="flex max-w-xl flex-col gap-5">
        <KeyValue
          items={[
            { label: "Platform Name", value: "DICNN — Dynamic Interactive CNN" },
            { label: "Active Default Model", value: activeChampion ? `${activeChampion.version} (${activeChampion.architecture})` : "No champion active" },
            { label: "Signed-in Profile", value: `${me?.user.display_name} (${me?.user.roles.map((r) => ROLE_LABELS[r] ?? r).join(", ")})` },
          ]}
        />

        <div className="border-t border-line pt-4">
          <h3 className="mb-3 text-xs font-bold tracking-wide text-muted uppercase">OCT Viewer Defaults</h3>
          <div className="flex flex-col gap-4">
            <Field label="Default Workspace View" htmlFor="def-view">
              <Select id="def-view" value={prefs.default_view} onChange={(e) => setPrefs({ ...prefs, default_view: e.target.value })}>
                <option value="segmentation">Segmentation Overlay</option>
                <option value="uncertainty">Uncertainty Analysis</option>
                <option value="annotation">Annotation Editor</option>
                <option value="comparison">Before / After Comparison</option>
              </Select>
            </Field>
            <Field label="Uncertainty Colour Map" htmlFor="cm" hint="Perceptually uniform and accessible for colour-vision deficiencies.">
              <Select id="cm" value={prefs.colormap} onChange={(e) => setPrefs({ ...prefs, colormap: e.target.value })}>
                <option value="magma">Magma</option>
                <option value="viridis">Viridis</option>
              </Select>
            </Field>
            <Slider
              label="Layer Fill Opacity"
              value={prefs.overlay_opacity}
              min={0}
              max={1}
              step={0.05}
              onChange={(v) => setPrefs({ ...prefs, overlay_opacity: v })}
              format={(v) => `${Math.round(v * 100)}%`}
            />
            <Slider
              label="Uncertainty Map Opacity"
              value={prefs.uncertainty_opacity}
              min={0}
              max={1}
              step={0.05}
              onChange={(v) => setPrefs({ ...prefs, uncertainty_opacity: v })}
              format={(v) => `${Math.round(v * 100)}%`}
            />
            <div className="flex items-center justify-between rounded-xl border border-line bg-porcelain/60 px-4 py-3">
              <div>
                <p className="text-xs font-semibold text-ink">Show Layer Boundaries</p>
                <p className="text-[11px] text-muted">Render crisp 1px layer edge contours on B-scans by default.</p>
              </div>
              <Switch label="Show layer boundaries" checked={prefs.show_outline} onChange={(v) => setPrefs({ ...prefs, show_outline: v })} />
            </div>
            <div className="flex items-center justify-between rounded-xl border border-line bg-porcelain/60 px-4 py-3">
              <div className="flex items-center gap-2.5">
                <Bell size={15} className="text-violet" />
                <div>
                  <p className="text-xs font-semibold text-ink">Review &amp; Job Toast Notifications</p>
                  <p className="text-[11px] text-muted">Display real-time confirmation toasts for saves and reviews.</p>
                </div>
              </div>
              <Switch label="Notifications" checked={prefs.auto_save_notice} onChange={(v) => setPrefs({ ...prefs, auto_save_notice: v })} />
            </div>
          </div>
        </div>

        <div className="pt-1">
          <Button
            variant="primary"
            busy={save.isPending}
            onClick={() =>
              save.mutate(undefined, {
                onSuccess: () => {
                  void qc.invalidateQueries({ queryKey: keys.me });
                  notify("General preferences saved.");
                },
              })
            }
          >
            Save Preferences
          </Button>
        </div>
      </div>
    </Section>
  );
}

function SecuritySection() {
  const { me, refresh } = useAuth();
  const { notify } = useToast();
  const [pwd, setPwd] = useState({ current: "", next: "", repeat: "" });
  const [enrol, setEnrol] = useState(false);
  const change = useAction(() => api.post("/auth/password", { current_password: pwd.current, new_password: pwd.next }), []);
  const u = me!.user;
  const mismatch = !!pwd.repeat && pwd.repeat !== pwd.next;

  return (
    <div className="flex flex-col gap-5">
      <Section title="Account &amp; Multi-Factor Authentication">
        <div className="flex flex-col gap-4">
          <KeyValue
            items={[
              { label: "Username", value: u.username, mono: true },
              { label: "Email", value: u.email ?? "—" },
              { label: "Assigned Roles", value: u.roles.map((r) => ROLE_LABELS[r] ?? r).join(", ") },
              { label: "Session Expiry", value: `${formatDateTime(me!.session_expires_at)} (idle limit ${me!.idle_timeout_minutes} min)` },
              { label: "Two-Factor Auth", value: <StatusBadge status={u.mfa_enabled ? "approved" : "draft"} label={u.mfa_enabled ? "Enabled (TOTP)" : "Disabled"} /> },
            ]}
          />
          {!u.mfa_enabled && (
            <div>
              <Button variant="soft" onClick={() => setEnrol(true)}>
                Enroll Two-Factor Authentication
              </Button>
            </div>
          )}
        </div>
      </Section>

      <Section title="Change Password" description="Updating your password signs out all other active sessions.">
        <form
          className="flex max-w-md flex-col gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            change.mutate(undefined, {
              onSuccess: () => {
                notify("Password updated. Other sessions were signed out.");
                setPwd({ current: "", next: "", repeat: "" });
              },
            });
          }}
        >
          {change.error && <Notice tone="danger">{change.error instanceof ApiError ? change.error.userMessage : "Password update failed."}</Notice>}
          <Field label="Current Password" htmlFor="cp">
            <Input id="cp" type="password" autoComplete="current-password" value={pwd.current} onChange={(e) => setPwd({ ...pwd, current: e.target.value })} />
          </Field>
          <Field label="New Password" htmlFor="np" hint="Minimum 12 characters, excluding your username.">
            <Input id="np" type="password" autoComplete="new-password" value={pwd.next} onChange={(e) => setPwd({ ...pwd, next: e.target.value })} />
          </Field>
          <Field label="Confirm New Password" htmlFor="rp" error={mismatch ? "Passwords do not match." : null}>
            <Input id="rp" type="password" autoComplete="new-password" invalid={mismatch} value={pwd.repeat} onChange={(e) => setPwd({ ...pwd, repeat: e.target.value })} />
          </Field>
          <div>
            <Button type="submit" variant="primary" busy={change.isPending} disabled={!pwd.current || pwd.next.length < 12 || pwd.next !== pwd.repeat}>
              Update Password
            </Button>
          </div>
        </form>
      </Section>

      <Dialog open={enrol} onClose={() => setEnrol(false)} title="Two-Factor Authentication">
        <EnrolStep
          onDone={async () => {
            await refresh();
            setEnrol(false);
            notify("Two-factor authentication enabled.");
          }}
        />
      </Dialog>
    </div>
  );
}

const SETTING_META: Record<string, { label: string; hint: string; min?: number; max?: number }> = {
  "inference.default_mc_samples": { label: "Default Monte Carlo Dropout Samples", hint: "Applied when segmentation runs without custom sample count.", min: 2, max: 50 },
  "inference.max_mc_samples": { label: "Maximum Monte Carlo Samples", hint: "Upper cap per inference request.", min: 2, max: 50 },
  "uploads.max_size_mib": { label: "Maximum Upload Size (MiB)", hint: "Maximum permitted OCT volume size per upload.", min: 1, max: 2048 },
  "security.require_mfa_for_admins": { label: "Enforce MFA for Administrators", hint: "Requires TOTP enrollment for all admin accounts at sign-in." },
};

function StorageSection() {
  const settings = useSystemSettings();
  if (settings.isPending) return <Section title="Data & Storage"><Skeleton className="h-44" /></Section>;
  if (settings.error) return <ErrorState error={settings.error} onRetry={() => settings.refetch()} />;
  const s = settings.data!;
  return (
    <Section title="Data Storage &amp; Server Policy" description="Content-addressed encrypted volume store and session timeout settings configured via server environment.">
      <div className="flex flex-col gap-4">
        <KeyValue
          items={[
            { label: "Max Upload Size", value: `${String(s.values["uploads.max_size_mib"] ?? "—")} MiB` },
            { label: "Storage Integrity", value: "SHA-256 content-addressed immutable blobs" },
            { label: "Session Idle Sign-out", value: `${s.server.session_idle_minutes} minutes` },
            { label: "Absolute Session Limit", value: `${s.server.session_absolute_hours} hours` },
            { label: "Failed Login Lockout", value: `${s.server.max_failed_logins} attempts (${s.server.lockout_minutes} min lockout)` },
            { label: "Inference Compute Device", value: String(s.server.device) },
          ]}
        />
      </div>
    </Section>
  );
}

function GovernanceSection() {
  const { notify } = useToast();
  const settings = useSystemSettings();
  const [values, setValues] = useState<Record<string, number | boolean>>({});
  useEffect(() => {
    if (settings.data) setValues(settings.data.values);
  }, [settings.data]);
  const save = useAction(() => api.put("/settings/system", { values }), [keys.settings]);

  if (settings.isPending) return <Section title="Model Governance"><Skeleton className="h-48" /></Section>;
  if (settings.error) return <ErrorState error={settings.error} onRetry={() => settings.refetch()} />;
  const s = settings.data!;

  return (
    <Section
      title="Model Governance &amp; System Policy"
      description={s.editable ? "Changes apply immediately and are recorded in the cryptographic audit log." : "Read-only view — administrator privileges required to modify system policies."}
    >
      <div className="flex max-w-lg flex-col gap-5">
        {save.error && <Notice tone="danger">{save.error instanceof ApiError ? save.error.userMessage : "Could not save settings."}</Notice>}
        {Object.entries(SETTING_META).map(([key, meta]) =>
          typeof values[key] === "boolean" ? (
            <Checkbox
              key={key}
              label={meta.label}
              description={meta.hint}
              disabled={!s.editable}
              checked={values[key] as boolean}
              onChange={(e) => setValues({ ...values, [key]: e.target.checked })}
            />
          ) : (
            <Field key={key} label={meta.label} hint={meta.hint} htmlFor={key}>
              <Input
                id={key}
                type="number"
                min={meta.min}
                max={meta.max}
                disabled={!s.editable}
                value={String(values[key] ?? "")}
                onChange={(e) => setValues({ ...values, [key]: Number(e.target.value) })}
              />
            </Field>
          ),
        )}
        <Notice tone="info" title="Two-Person Promotion Guardrail">
          Automatic deployment of challenger models is permanently disabled. Every model promotion requires passing validation gates, second-person approval, and explicit activation.
        </Notice>
        {s.editable && (
          <div>
            <Button variant="primary" busy={save.isPending} onClick={() => save.mutate(undefined, { onSuccess: () => notify("System governance policy saved.") })}>
              Save Policy
            </Button>
          </div>
        )}
      </div>
    </Section>
  );
}

function IntegrationsSection() {
  const { notify } = useToast();
  const tokens = useTokens();
  const [name, setName] = useState("3D Slicer Workstation");
  const [days, setDays] = useState(90);
  const [shown, setShown] = useState<string | null>(null);
  const create = useAction(() => api.post("/auth/tokens", { name, days }, { schema: TokenSchema }), [keys.tokens]);
  const revoke = useAction((id: string) => api.delete(`/auth/tokens/${id}`, { schema: TokenSchema }), [keys.tokens]);

  return (
    <div className="flex flex-col gap-5">
      <Section title="Personal Access Tokens (3D Slicer &amp; API)" description="Authenticate the 3D Slicer OCT extension or automated research scripts with scoped personal tokens.">
        <div className="flex flex-wrap items-end gap-3">
          <div className="w-64">
            <Field label="Token Name" htmlFor="tn">
              <Input id="tn" value={name} onChange={(e) => setName(e.target.value)} maxLength={80} />
            </Field>
          </div>
          <div className="w-36">
            <Field label="Validity" htmlFor="td">
              <Select id="td" value={days} onChange={(e) => setDays(Number(e.target.value))}>
                {[7, 30, 90, 180, 365].map((d) => (
                  <option key={d} value={d}>
                    {d} days
                  </option>
                ))}
              </Select>
            </Field>
          </div>
          <Button
            variant="primary"
            icon={<KeyRound size={14} />}
            busy={create.isPending}
            disabled={!name.trim()}
            onClick={() => create.mutate(undefined, { onSuccess: (t) => setShown(t.token ?? null), onError: (e) => notify(e instanceof ApiError ? e.userMessage : "Token creation failed.", "danger") })}
          >
            Generate Token
          </Button>
        </div>
      </Section>

      <Section title="Active Tokens" flush>
        <DataTable
          caption="Access tokens"
          loading={tokens.isPending}
          error={tokens.error}
          rows={tokens.data}
          rowKey={(t) => t.id}
          empty={<p className="px-5 py-6 text-sm text-muted">No API access tokens created yet.</p>}
          columns={[
            { key: "name", header: "Name", cell: (t) => <span className="font-semibold text-ink">{t.name}</span> },
            { key: "prefix", header: "Prefix", cell: (t) => <span className="font-mono text-xs text-muted">{t.prefix}…</span> },
            { key: "created", header: "Created", cell: (t) => formatDate(t.created_at) },
            { key: "used", header: "Last Used", cell: (t) => formatRelative(t.last_used_at) },
            {
              key: "status",
              header: "Status",
              cell: (t) =>
                t.revoked_at ? (
                  <StatusBadge status="cancelled" label="Revoked" />
                ) : new Date(t.expires_at) < new Date() ? (
                  <StatusBadge status="cancelled" label="Expired" />
                ) : (
                  <StatusBadge status="approved" label={`Until ${formatDate(t.expires_at)}`} />
                ),
            },
            {
              key: "act",
              header: "",
              cell: (t) =>
                !t.revoked_at && (
                  <Button size="sm" variant="danger" onClick={() => revoke.mutate(t.id, { onSuccess: () => notify("Access token revoked.") })}>
                    Revoke
                  </Button>
                ),
            },
          ]}
        />
      </Section>

      <Dialog open={!!shown} onClose={() => setShown(null)} title="Copy New Access Token" description="This secret token is shown once only. Store it securely in 3D Slicer or your environment." footer={<Button variant="primary" onClick={() => setShown(null)}>Done</Button>}>
        <p className="rounded-xl border border-line bg-porcelain p-3.5 font-mono text-xs break-all text-ink select-all">{shown}</p>
      </Dialog>
    </div>
  );
}

function HealthDetailSection({ canOps }: { canOps: boolean }) {
  const ops = useOperations(canOps);
  if (!canOps) {
    return (
      <Section title="System Health">
        <p className="text-sm text-muted">Detailed operations diagnostics require the <code className="font-mono text-xs">job:read</code> permission.</p>
      </Section>
    );
  }
  if (ops.isPending) return <Section title="System Health"><Skeleton className="h-44" /></Section>;
  if (ops.error || !ops.data) return <ErrorState error={ops.error} onRetry={() => ops.refetch()} />;
  const d = ops.data;
  return (
    <Section
      title="Operations &amp; Service Diagnostics"
      actions={
        <Link to="/operations" className="text-xs font-semibold text-violet hover:underline">
          Full Operations View
        </Link>
      }
    >
      <KeyValue
        columns={2}
        items={[
          { label: "API Version", value: d.api_version, mono: true },
          { label: "Database Schema", value: d.database_revision ?? "unknown", mono: true },
          { label: "Encryption at Rest", value: d.encryption_at_rest ? "Enabled (AES-GCM)" : "Disabled (Dev)" },
          { label: "Transport TLS", value: d.tls ? "Enabled" : "Localhost Dev" },
          { label: "Last Signed Backup", value: d.last_backup ? formatDateTime(d.last_backup.at) : "None recorded" },
          { label: "Grouped Server Errors", value: d.errors.length.toLocaleString() },
        ]}
      />
    </Section>
  );
}

function SystemHealthRail({ canOps }: { canOps: boolean }) {
  const ops = useOperations(canOps);
  const compute = useCompute();
  const d = ops.data;
  const g = compute.data?.gpu;
  const w = compute.data?.worker;

  const inferenceOk = d ? d.inference.mode === "in-process" || d.inference.health?.status === "ok" : null;
  const dbOk = d ? !!d.database_revision : null;

  const items = [
    {
      label: "Inference Service",
      icon: <Activity size={14} />,
      status: inferenceOk === null ? "draft" : inferenceOk ? "active" : "failed",
      text: inferenceOk === null ? "Unknown" : inferenceOk ? "Running" : "Degraded",
    },
    {
      label: "Training Worker",
      icon: <Cpu size={14} />,
      status: w?.alive ? "active" : "stopped",
      text: w?.alive ? "Running" : "Idle / Offline",
    },
    {
      label: "Database",
      icon: <Database size={14} />,
      status: dbOk === null ? "draft" : dbOk ? "active" : "failed",
      text: dbOk === null ? "Checking" : dbOk ? "Connected" : "Unavailable",
    },
    {
      label: "Storage Store",
      icon: <HardDrive size={14} />,
      status: d?.encryption_at_rest ? "active" : "candidate",
      text: d ? (d.encryption_at_rest ? "Encrypted" : "Plaintext Dev") : "Checking",
    },
    {
      label: g?.available ? `GPU (${g.name?.split(" ").slice(0, 2).join(" ") ?? "CUDA"})` : "GPU Compute",
      icon: <Cpu size={14} />,
      status: g?.available ? "active" : "stopped",
      text: g?.available ? `Online (${g.utilization_pct ?? 0}%)` : "Not Detected",
    },
  ];

  return (
    <Section title="System Health" description="Live platform telemetry">
      <ul className="divide-y divide-line">
        {items.map((row) => (
          <li key={row.label} className="flex items-center justify-between gap-2 py-2.5 text-xs">
            <span className="flex items-center gap-2 font-medium text-ink-2">
              <span className="text-violet">{row.icon}</span>
              <span className="truncate">{row.label}</span>
            </span>
            <StatusBadge status={row.status} label={row.text} />
          </li>
        ))}
      </ul>
    </Section>
  );
}
