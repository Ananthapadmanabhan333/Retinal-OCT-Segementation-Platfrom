import { Download, Plus, Search, ShieldCheck, UserPlus } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router";
import { useAuth } from "@/auth/AuthProvider";
import { Page } from "@/components/AppShell";
import {
  Button,
  Checkbox,
  DataTable,
  Dialog,
  Field,
  Input,
  KeyValue,
  Mono,
  Notice,
  PageHeader,
  Section,
  Select,
  StatusBadge,
  useToast,
} from "@/components/ui";
import { API, api, ApiError } from "@/lib/api";
import { formatDateTime, formatRelative, humanAction, initials, ROLE_LABELS, shortHash } from "@/lib/format";
import { keys, useAction, useAudit, useUsers, useVerifyAudit } from "@/lib/queries";
import { AdminUserSchema, type AdminUser, type AuditItem } from "@/lib/schemas";

// --- Screen 11B: User Management ----------------------------------------------------------------
function generatePassword(): string {
  const alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789-"; // pragma: allowlist secret
  const bytes = crypto.getRandomValues(new Uint8Array(20));
  return Array.from(bytes, (b) => alphabet[b % alphabet.length]).join("");
}

function userStatus(u: AdminUser): string {
  if (!u.is_active) return "inactive";
  if (u.locked_until && new Date(u.locked_until) > new Date()) return "locked";
  return "active";
}

export function UsersPage() {
  const { me, can } = useAuth();
  const users = useUsers();
  const [editing, setEditing] = useState<AdminUser | null>(null);
  const [creating, setCreating] = useState(false);
  const [search, setSearch] = useState("");
  const [roleFilter, setRoleFilter] = useState("");
  const roles = me?.roles_catalog ?? {};

  const filteredUsers = useMemo(() => {
    const q = search.trim().toLowerCase();
    return (users.data ?? []).filter((u) => {
      if (roleFilter && !u.roles.includes(roleFilter)) return false;
      if (
        q &&
        !u.display_name.toLowerCase().includes(q) &&
        !u.username.toLowerCase().includes(q) &&
        !(u.email ?? "").toLowerCase().includes(q)
      ) {
        return false;
      }
      return true;
    });
  }, [users.data, search, roleFilter]);

  return (
    <Page wide>
      <PageHeader
        title="User Management"
        description="Role-based access control across Clinicians, Annotators, Researchers, and Administrators. Accounts are deactivated rather than deleted to preserve audit traceability."
        actions={
          <>
            {can("audit:read") && (
              <Link to="/audit">
                <Button variant="secondary">View Audit Logs</Button>
              </Link>
            )}
            <Button variant="primary" icon={<UserPlus size={15} />} onClick={() => setCreating(true)}>
              Add User
            </Button>
          </>
        }
      />
      <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,2.2fr)_minmax(0,1fr)]">
        <Section
          title="Workspace Members"
          flush
          actions={
            <div className="flex flex-wrap items-center gap-2">
              <div className="relative w-52">
                <Search size={14} className="pointer-events-none absolute top-1/2 left-2.5 -translate-y-1/2 text-faint" />
                <Input placeholder="Search users…" value={search} onChange={(e) => setSearch(e.target.value)} className="h-8 pl-8 text-xs" />
              </div>
              <Select aria-label="Filter by role" value={roleFilter} onChange={(e) => setRoleFilter(e.target.value)} className="h-8 w-36 text-xs">
                <option value="">All roles</option>
                {Object.entries(roles).map(([id, r]) => (
                  <option key={id} value={id}>
                    {ROLE_LABELS[id] ?? r.label}
                  </option>
                ))}
              </Select>
            </div>
          }
        >
          <DataTable
            caption="Users"
            loading={users.isPending}
            error={users.error}
            onRetry={() => users.refetch()}
            rows={filteredUsers}
            rowKey={(u) => u.id}
            onRowClick={setEditing}
            columns={[
              {
                key: "name",
                header: "User",
                cell: (u) => (
                  <div className="flex items-center gap-3">
                    <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-lavender text-xs font-bold text-violet">
                      {initials(u.display_name || u.username)}
                    </span>
                    <div className="min-w-0">
                      <span className="block truncate font-semibold text-ink">{u.display_name}</span>
                      <span className="block truncate text-xs text-muted">{u.email ?? u.username}</span>
                    </div>
                  </div>
                ),
              },
              {
                key: "roles",
                header: "Role",
                cell: (u) => (
                  <div className="flex flex-wrap gap-1">
                    {u.roles.map((r) => (
                      <span key={r} className="rounded-md bg-porcelain px-2 py-0.5 text-xs font-medium text-ink-2 ring-1 ring-line">
                        {ROLE_LABELS[r] ?? r}
                      </span>
                    ))}
                  </div>
                ),
              },
              { key: "status", header: "Status", cell: (u) => <StatusBadge status={userStatus(u)} label={userStatus(u) === "active" ? "Active" : undefined} /> },
              {
                key: "mfa",
                header: "MFA",
                cell: (u) =>
                  u.mfa_enabled ? (
                    <span className="text-xs font-semibold text-ok">Enabled</span>
                  ) : (
                    <span className={`text-xs font-medium ${u.roles.includes("admin") ? "text-amber" : "text-muted"}`}>Off</span>
                  ),
              },
              { key: "last", header: "Last Active", cell: (u) => formatRelative(u.last_login_at) },
              { key: "sessions", header: "Sessions", align: "right", cell: (u) => u.active_sessions },
            ]}
          />
        </Section>

        <Section title="Role Permissions Catalog" description="Enforced server-side by FastAPI RBAC.">
          <dl className="flex flex-col gap-3.5">
            {Object.entries(roles).map(([id, r]) => (
              <div key={id} className="rounded-xl border border-line bg-porcelain/60 p-3">
                <dt className="text-xs font-bold text-ink">{ROLE_LABELS[id] ?? r.label}</dt>
                <dd className="mt-0.5 text-xs text-muted">{r.description}</dd>
              </div>
            ))}
          </dl>
        </Section>
      </div>

      <CreateUserDialog open={creating} onClose={() => setCreating(false)} roles={roles} />
      {editing && <EditUserDialog user={editing} onClose={() => setEditing(null)} roles={roles} self={editing.id === me?.user.id} />}
    </Page>
  );
}

function RolePicker({ roles, value, onChange }: { roles: Record<string, { label: string; description: string }>; value: string[]; onChange: (v: string[]) => void }) {
  return (
    <fieldset className="flex flex-col gap-2">
      <legend className="mb-1 text-xs font-semibold text-ink">Assigned Roles</legend>
      {Object.entries(roles).map(([id, r]) => (
        <Checkbox
          key={id}
          label={ROLE_LABELS[id] ?? r.label}
          description={r.description}
          checked={value.includes(id)}
          onChange={(e) => onChange(e.target.checked ? [...value, id] : value.filter((x) => x !== id))}
        />
      ))}
    </fieldset>
  );
}

function CreateUserDialog({ open, onClose, roles }: { open: boolean; onClose: () => void; roles: Record<string, { label: string; description: string }> }) {
  const { notify } = useToast();
  const [form, setForm] = useState({ username: "", display_name: "", email: "", roles: ["annotator"], temporary_password: generatePassword() });
  const [created, setCreated] = useState<{ username: string; password: string } | null>(null);
  const create = useAction(() => api.post("/users", { ...form, email: form.email || null }, { schema: AdminUserSchema }), [keys.users]);
  const fieldError = (name: string) => (create.error instanceof ApiError ? create.error.fields.find((f) => f.field === name)?.message : undefined);
  const usernameOk = /^[a-z0-9][a-z0-9._-]{2,63}$/.test(form.username);
  const close = () => {
    setCreated(null);
    create.reset();
    setForm({ username: "", display_name: "", email: "", roles: ["annotator"], temporary_password: generatePassword() });
    onClose();
  };
  return (
    <Dialog
      open={open}
      onClose={close}
      title={created ? "User Provisioned" : "Invite / Add User"}
      width="lg"
      footer={
        created ? (
          <Button variant="primary" onClick={close}>
            Done
          </Button>
        ) : (
          <>
            <Button onClick={close}>Cancel</Button>
            <Button
              variant="primary"
              icon={<Plus size={14} />}
              busy={create.isPending}
              disabled={!usernameOk || !form.display_name || !form.roles.length || form.temporary_password.length < 12}
              onClick={() =>
                create.mutate(undefined, {
                  onSuccess: () => {
                    setCreated({ username: form.username, password: form.temporary_password });
                    notify("User account created.");
                  },
                })
              }
            >
              Create Account
            </Button>
          </>
        )
      }
    >
      {created ? (
        <div className="flex flex-col gap-3">
          <Notice tone="success" title="Account ready">
            Share these initial credentials via a secure channel. The temporary password is displayed only once and must be changed on first sign-in.
          </Notice>
          <KeyValue items={[{ label: "Username", value: created.username, mono: true }, { label: "Temporary Password", value: <span className="select-all">{created.password}</span>, mono: true }]} />
        </div>
      ) : (
        <div className="grid gap-5 sm:grid-cols-2">
          <div className="flex flex-col gap-4">
            {create.error && <Notice tone="danger">{create.error instanceof ApiError ? create.error.userMessage : "Could not add user."}</Notice>}
            <Field label="Username" htmlFor="un" hint="Lowercase letters, digits, dot, dash or underscore." error={form.username && !usernameOk ? "3–64 characters: a–z, 0–9, . _ -" : fieldError("username")}>
              <Input id="un" value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value.toLowerCase() })} invalid={!!form.username && !usernameOk} />
            </Field>
            <Field label="Full Name" htmlFor="dn">
              <Input id="dn" value={form.display_name} onChange={(e) => setForm({ ...form, display_name: e.target.value })} placeholder="Dr. Alex Rivera" />
            </Field>
            <Field label="Work Email" htmlFor="em" optional error={fieldError("email")}>
              <Input id="em" type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} placeholder="name@institute.org" />
            </Field>
            <Field label="Temporary Password" htmlFor="tp" hint="User replaces this password at first sign-in.">
              <div className="flex gap-2">
                <Input id="tp" className="font-mono text-xs" value={form.temporary_password} onChange={(e) => setForm({ ...form, temporary_password: e.target.value })} />
                <Button size="sm" onClick={() => setForm({ ...form, temporary_password: generatePassword() })}>
                  Regenerate
                </Button>
              </div>
            </Field>
          </div>
          <RolePicker roles={roles} value={form.roles} onChange={(r) => setForm({ ...form, roles: r })} />
        </div>
      )}
    </Dialog>
  );
}

function EditUserDialog({ user, onClose, roles, self }: { user: AdminUser; onClose: () => void; roles: Record<string, { label: string; description: string }>; self: boolean }) {
  const { notify } = useToast();
  const [form, setForm] = useState({ display_name: user.display_name, email: user.email ?? "", roles: user.roles, is_active: user.is_active });
  const [tempPassword, setTempPassword] = useState<string | null>(null);
  const run = useAction(
    (v: { path: string; method: "post" | "patch"; body?: unknown }) =>
      v.method === "patch"
        ? api.patch(`/users/${user.id}${v.path}`, v.body, { schema: AdminUserSchema })
        : api.post(`/users/${user.id}${v.path}`, v.body, { schema: AdminUserSchema }),
    [keys.users],
  );
  const act = (path: string, method: "post" | "patch", body: unknown, message: string) =>
    run.mutate({ path, method, body }, { onSuccess: () => notify(message), onError: (e) => notify(e instanceof ApiError ? e.userMessage : "Update failed.", "danger") });
  const locked = user.locked_until && new Date(user.locked_until) > new Date();

  return (
    <Dialog
      open
      onClose={onClose}
      width="lg"
      title={`Edit Permissions — ${user.display_name}`}
      description={`${user.username} · Provisioned ${formatDateTime(user.created_at)}`}
      footer={
        <>
          <Button onClick={onClose}>Close</Button>
          <Button variant="primary" busy={run.isPending} disabled={!form.roles.length || !form.display_name} onClick={() => act("", "patch", { ...form, email: form.email || null }, "User permissions updated.")}>
            Save Changes
          </Button>
        </>
      }
    >
      <div className="grid gap-6 sm:grid-cols-2">
        <div className="flex flex-col gap-4">
          <Field label="Display Name" htmlFor="edn">
            <Input id="edn" value={form.display_name} onChange={(e) => setForm({ ...form, display_name: e.target.value })} />
          </Field>
          <Field label="Work Email" htmlFor="eem" optional>
            <Input id="eem" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
          </Field>
          <Checkbox
            label="Account Active"
            description={self ? "You cannot deactivate your own active administrator account." : "Deactivating revokes all sessions immediately."}
            disabled={self}
            checked={form.is_active}
            onChange={(e) => setForm({ ...form, is_active: e.target.checked })}
          />
          <div className="flex flex-col gap-2 border-t border-line pt-4">
            <p className="text-xs font-semibold text-ink">Security &amp; Recovery</p>
            {tempPassword ? (
              <Notice tone="success" title="Temporary password issued">
                <span className="font-mono text-xs select-all">{tempPassword}</span>
              </Notice>
            ) : (
              <Button
                size="sm"
                onClick={() => {
                  const pwd = generatePassword();
                  run.mutate({ path: "/reset-password", method: "post", body: { temporary_password: pwd } }, { onSuccess: () => setTempPassword(pwd), onError: (e) => notify(e instanceof ApiError ? e.userMessage : "Reset failed.", "danger") });
                }}
              >
                Issue Temporary Password
              </Button>
            )}
            {locked && <Button size="sm" onClick={() => act("/unlock", "post", undefined, "Account unlocked.")}>Unlock Account</Button>}
            {user.mfa_enabled && !self && <Button size="sm" onClick={() => act("/reset-mfa", "post", undefined, "Two-factor authentication reset.")}>Reset Two-Factor Auth</Button>}
            {user.active_sessions > 0 && (
              <Button size="sm" variant="danger" onClick={() => act("/revoke-sessions", "post", undefined, "All active sessions revoked.")}>
                Revoke {user.active_sessions} Active Session{user.active_sessions === 1 ? "" : "s"}
              </Button>
            )}
          </div>
        </div>
        <RolePicker roles={roles} value={form.roles} onChange={(r) => setForm({ ...form, roles: r })} />
      </div>
    </Dialog>
  );
}

// --- Screen 11A: Audit Logs ---------------------------------------------------------------------
const OBJECT_TYPES = ["", "user", "session", "api_token", "upload", "image", "prediction", "annotation", "model", "dataset", "job", "settings", "audit"];

export function AuditPage() {
  const { can } = useAuth();
  const [draft, setDraft] = useState({ actor: "", action: "", object_type: "", since: "", until: "" });
  const [filters, setFilters] = useState(draft);
  const [cursor, setCursor] = useState<number[]>([]);
  const before = cursor[cursor.length - 1] ?? null;
  const audit = useAudit(toQuery(filters), before);
  const verify = useVerifyAudit();
  const [detail, setDetail] = useState<AuditItem | null>(null);
  const exportHref = `${API}/audit/export.csv?${new URLSearchParams(toQuery(filters))}`;

  return (
    <Page wide>
      <PageHeader
        title="Audit Logs"
        description="Tamper-evident append-only audit trail covering authentication events, OCT uploads, segmentation predictions, expert annotations, dataset updates, and model deployments."
        actions={
          <>
            {can("user:manage") && (
              <Link to="/users">
                <Button variant="secondary">User Management</Button>
              </Link>
            )}
            <a
              href={exportHref}
              className="inline-flex h-9 items-center gap-2 rounded-lg border border-line-strong bg-surface px-4 text-sm font-medium text-ink shadow-[0_1px_2px_rgba(16,17,47,0.04)] transition-colors hover:bg-lavender/50 hover:text-violet"
            >
              <Download size={14} />
              Export CSV
            </a>
            <Button variant="primary" icon={<ShieldCheck size={15} />} busy={verify.isPending} onClick={() => verify.mutate()}>
              Verify Hash Chain
            </Button>
          </>
        }
      />

      {verify.data && (
        <Notice
          tone={verify.data.valid ? "success" : "danger"}
          className="mb-5"
          title={verify.data.valid ? "Cryptographic audit chain verified intact" : `Audit chain mismatch detected at sequence #${verify.data.broken_at_seq}`}
        >
          {verify.data.valid
            ? `${verify.data.records.toLocaleString()} records verified at ${formatDateTime(verify.data.verified_at)} · Chain head ${shortHash(verify.data.head ?? "", 16)}.`
            : "A record was modified or deleted outside the application. Preserve database state for forensic investigation."}
        </Notice>
      )}
      {verify.error && (
        <Notice tone="danger" className="mb-5">
          {verify.error instanceof ApiError ? verify.error.userMessage : "Verification failed."}
        </Notice>
      )}

      <Section title="Event Trail" flush>
        <form
          className="grid gap-3 border-b border-line bg-porcelain/50 px-5 py-4 md:grid-cols-[1fr_1fr_1fr_auto_auto_auto]"
          onSubmit={(e) => {
            e.preventDefault();
            setCursor([]);
            setFilters(draft);
          }}
        >
          <Field label="User" htmlFor="fa">
            <Input id="fa" value={draft.actor} onChange={(e) => setDraft({ ...draft, actor: e.target.value })} placeholder="Username" />
          </Field>
          <Field label="Action Prefix" htmlFor="fx">
            <Input id="fx" value={draft.action} onChange={(e) => setDraft({ ...draft, action: e.target.value })} placeholder="e.g. model. or annotation." />
          </Field>
          <Field label="Resource Type" htmlFor="fo">
            <Select id="fo" value={draft.object_type} onChange={(e) => setDraft({ ...draft, object_type: e.target.value })}>
              {OBJECT_TYPES.map((t) => (
                <option key={t} value={t}>
                  {t ? t.replace("_", " ") : "All resources"}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="From" htmlFor="fs">
            <Input id="fs" type="date" value={draft.since} onChange={(e) => setDraft({ ...draft, since: e.target.value })} />
          </Field>
          <Field label="To" htmlFor="fu">
            <Input id="fu" type="date" value={draft.until} onChange={(e) => setDraft({ ...draft, until: e.target.value })} />
          </Field>
          <div className="flex items-end gap-1.5">
            <Button type="submit" variant="primary">
              Filter
            </Button>
          </div>
        </form>

        <DataTable
          caption="Audit records"
          loading={audit.isPending}
          error={audit.error}
          onRetry={() => audit.refetch()}
          rows={audit.data?.items}
          rowKey={(r) => String(r.seq)}
          onRowClick={setDetail}
          empty={<p className="px-5 py-8 text-center text-sm text-muted">No audit events match the active filters.</p>}
          columns={[
            { key: "seq", header: "Seq", align: "right", cell: (r) => <span className="text-xs text-muted">#{r.seq}</span> },
            { key: "ts", header: "Timestamp", cell: (r) => <span className="whitespace-nowrap text-xs text-ink-2">{formatDateTime(r.ts)}</span> },
            { key: "actor", header: "User", cell: (r) => <span className="font-semibold text-ink">{r.actor}</span> },
            { key: "action", header: "Action", cell: (r) => humanAction(r.action) },
            {
              key: "object",
              header: "Resource",
              cell: (r) => (
                <span className="inline-flex items-center gap-1.5">
                  <span className="rounded bg-lavender px-1.5 py-0.5 text-[11px] font-medium text-violet">{r.object_type}</span>
                  <Mono className="text-ink-2">{r.object_id.slice(0, 18)}</Mono>
                </span>
              ),
            },
            { key: "ip", header: "Origin IP", cell: (r) => <span className="font-mono text-xs text-muted">{r.ip ?? "—"}</span> },
          ]}
        />

        <div className="flex items-center justify-between border-t border-line px-5 py-3">
          <span className="text-xs text-muted">Click any event row to inspect cryptographic hashes and JSON payload.</span>
          <div className="flex gap-2">
            <Button size="sm" disabled={!cursor.length} onClick={() => setCursor(cursor.slice(0, -1))}>
              Newer
            </Button>
            <Button size="sm" disabled={!audit.data?.next_before_seq} onClick={() => audit.data?.next_before_seq && setCursor([...cursor, audit.data.next_before_seq])}>
              Older
            </Button>
          </div>
        </div>
      </Section>

      <Dialog open={!!detail} onClose={() => setDetail(null)} title={detail ? `Audit Event #${detail.seq}` : ""} description={detail ? humanAction(detail.action) : undefined} width="lg">
        {detail && (
          <div className="flex flex-col gap-4">
            <KeyValue
              items={[
                { label: "Timestamp", value: formatDateTime(detail.ts) },
                { label: "Actor", value: `${detail.actor}${detail.actor_id ? ` (${detail.actor_id})` : ""}` },
                { label: "Resource", value: `${detail.object_type} · ${detail.object_id}` },
                { label: "Origin IP", value: detail.ip ?? "—" },
                { label: "Record SHA-256", value: detail.hash, mono: true },
                { label: "Previous Hash", value: detail.prev_hash, mono: true },
              ]}
            />
            <div>
              <p className="mb-1.5 text-xs font-semibold text-ink">Structured Event Details</p>
              <pre className="max-h-64 overflow-auto rounded-xl border border-line bg-porcelain p-3.5 font-mono text-xs text-ink">
                {JSON.stringify(detail.details, null, 2)}
              </pre>
            </div>
          </div>
        )}
      </Dialog>
    </Page>
  );
}

function toQuery(f: { actor: string; action: string; object_type: string; since: string; until: string }): Record<string, string> {
  return {
    actor: f.actor.trim(),
    action: f.action.trim(),
    object_type: f.object_type,
    since: f.since ? new Date(`${f.since}T00:00:00`).toISOString() : "",
    until: f.until ? new Date(`${f.until}T23:59:59`).toISOString() : "",
  };
}
