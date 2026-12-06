import {
  Activity,
  Boxes,
  CheckCircle2,
  ChevronRight,
  ClipboardCheck,
  Cpu,
  Database,
  Eye,
  FileCheck2,
  ScanLine,
  Upload,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router";
import { useAuth } from "@/auth/AuthProvider";
import { Page } from "@/components/AppShell";
import {
  Button,
  DiceGauge,
  ErrorState,
  LineChart,
  MetricCard,
  Notice,
  PageHeader,
  Section,
  Select,
  Skeleton,
  StatusBadge,
} from "@/components/ui";
import { formatDateTime, formatNumber, formatRelative, humanAction } from "@/lib/format";
import { useCompute, useDashboard, useExperiment, useExperiments, useModels } from "@/lib/queries";
import { useIntensity } from "@/workspace/data";

/** Renders a real B-scan PNG thumbnail fetched from the authenticated API. */
function ScanThumb({ imageId, label }: { imageId: string; label: string }) {
  const intensity = useIntensity(imageId, 0);
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const c = canvasRef.current;
    const bmp = intensity.data;
    if (!c || !bmp) return;
    c.width = 240;
    c.height = 120;
    const ctx = c.getContext("2d");
    if (!ctx) return;
    ctx.fillStyle = "#0A0B1A";
    ctx.fillRect(0, 0, c.width, c.height);
    const scale = Math.max(c.width / bmp.width, c.height / bmp.height);
    const dw = bmp.width * scale;
    const dh = bmp.height * scale;
    ctx.drawImage(bmp, (c.width - dw) / 2, (c.height - dh) / 2, dw, dh);
  }, [intensity.data]);

  return (
    <div className="relative h-24 w-full overflow-hidden rounded-xl border border-viewer-line bg-viewer">
      {intensity.data ? (
        <canvas ref={canvasRef} aria-label={`B-scan preview for ${label}`} className="h-full w-full object-cover" />
      ) : (
        <div className="flex h-full items-center justify-center text-xs text-viewer-muted">
          {intensity.isPending ? "Loading B-scan…" : "Preview unavailable"}
        </div>
      )}
      <span className="absolute right-2 bottom-2 rounded-md bg-navy/80 px-2 py-0.5 font-mono text-[10px] text-viewer-text backdrop-blur-xs">
        {label}
      </span>
    </div>
  );
}

export function DashboardPage() {
  const { can } = useAuth();
  const [rangeDays, setRangeDays] = useState<"7" | "30" | "all">("30");
  const dash = useDashboard();
  const models = useModels();
  const experiments = useExperiments();
  const compute = useCompute();

  const d = dash.data;
  const latestRunName = useMemo(() => {
    const runs = experiments.data ?? [];
    if (!runs.length) return null;
    const sorted = [...runs].sort((a, b) => new Date(b.modified).getTime() - new Date(a.modified).getTime());
    return sorted[0]?.run ?? null;
  }, [experiments.data]);
  const latestExp = useExperiment(latestRunName);

  const performanceSeries = useMemo(() => {
    const h = latestExp.data?.history ?? [];
    if (!h.length) return [];
    const dicePts = h
      .filter((r) => Number.isFinite(r.val_dice_fg))
      .map((r) => ({ x: r.epoch ?? 0, y: Number(r.val_dice_fg) }));
    const iouPts = h
      .filter((r) => Number.isFinite(r.val_iou_fg))
      .map((r) => ({ x: r.epoch ?? 0, y: Number(r.val_iou_fg) }));
    const out = [];
    if (dicePts.length) out.push({ name: "Val Dice", colour: "#7028E8", points: dicePts });
    if (iouPts.length) out.push({ name: "Val IoU", colour: "#38BDF8", points: iouPts });
    return out;
  }, [latestExp.data]);

  const filteredActivity = useMemo(() => {
    const list = d?.activity ?? [];
    if (rangeDays === "all") return list;
    const cutoff = Date.now() - Number(rangeDays) * 86_400_000;
    return list.filter((a) => new Date(a.ts).getTime() >= cutoff);
  }, [d?.activity, rangeDays]);

  const activeDice = d?.active_model?.metrics.val_dice_fg ?? null;
  const activeIoU = d?.active_model?.metrics.val_iou_fg ?? null;
  const latestScan = d?.recent_images[0] ?? null;

  return (
    <Page wide>
      <PageHeader
        title="Dashboard"
        description="System Overview — real-time segmentation, review queue, model governance and compute status."
        actions={
          <>
            <Select
              aria-label="Activity range"
              value={rangeDays}
              onChange={(e) => setRangeDays(e.target.value as "7" | "30" | "all")}
              className="w-36"
            >
              <option value="7">Last 7 Days</option>
              <option value="30">Last 30 Days</option>
              <option value="all">All Recorded</option>
            </Select>
            {can("image:upload") && (
              <Link to="/upload">
                <Button variant="primary" icon={<Upload size={15} />}>
                  Upload OCT
                </Button>
              </Link>
            )}
          </>
        }
      />

      {dash.error ? (
        <ErrorState error={dash.error} onRetry={() => dash.refetch()} />
      ) : (
        <div className="flex flex-col gap-6">
          {!d?.active_model && d && (
            <Notice tone="warning" title="No active champion model for inference">
              {can("model:manage") ? (
                <>
                  Register a validated checkpoint and activate it on{" "}
                  <Link className="font-semibold text-violet underline" to="/models">
                    Model Management
                  </Link>
                  .
                </>
              ) : (
                "Ask a researcher or administrator to activate an approved model before running segmentation."
              )}
            </Notice>
          )}

          {/* Row 1: 4 KPI Metric Cards */}
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            {d ? (
              <>
                <MetricCard
                  label="Total OCT Scans"
                  value={d.counts.images.toLocaleString()}
                  sublabel="Registered volumes"
                  icon={<ScanLine size={20} />}
                  tone="violet"
                  to="/images"
                />
                <MetricCard
                  label="Segmented (24h)"
                  value={d.counts.predictions_24h.toLocaleString()}
                  sublabel="Inference runs in last 24h"
                  icon={<Eye size={20} />}
                  tone="accent"
                  to="/workspace"
                />
                <MetricCard
                  label="Approved Annotations"
                  value={d.counts.approved.toLocaleString()}
                  sublabel={`${d.counts.awaiting_review} pending review · ${d.counts.my_drafts} drafts`}
                  icon={<FileCheck2 size={20} />}
                  tone="ok"
                  to="/reviews"
                />
                <MetricCard
                  label="Model Versions"
                  value={models.data ? models.data.length.toLocaleString() : "—"}
                  sublabel={d.active_model ? `Champion: ${d.active_model.version}` : "No champion active"}
                  icon={<Boxes size={20} />}
                  tone="amber"
                  to="/models"
                />
              </>
            ) : (
              Array.from({ length: 4 }, (_, i) => <Skeleton key={i} className="h-24 rounded-2xl" />)
            )}
          </div>

          {/* Row 2: Performance Chart + Overall Dice Donut */}
          <div className="grid gap-6 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
            <Section
              title="Segmentation Performance"
              description={
                latestExp.data
                  ? `Validation curves from latest training run: ${latestExp.data.name ?? latestExp.data.run} (research validation split)`
                  : "Validation Dice and IoU from recorded training experiments"
              }
              actions={
                can("experiment:read") && (
                  <Link to="/experiments" className="text-xs font-semibold text-violet hover:underline">
                    View experiments
                  </Link>
                )
              }
            >
              {experiments.isPending || latestExp.isPending ? (
                <Skeleton className="h-56" />
              ) : performanceSeries.length > 0 ? (
                <LineChart
                  title="Segmentation Performance"
                  xLabel="Epoch"
                  yLabel="Score"
                  yDomain={[0, 1]}
                  area
                  height={235}
                  series={performanceSeries}
                />
              ) : (
                <div className="flex h-56 flex-col items-center justify-center rounded-xl border border-dashed border-line bg-porcelain/70 px-6 text-center">
                  <Activity size={24} className="mb-2 text-faint" />
                  <p className="text-sm font-semibold text-ink">No experiment curves available yet</p>
                  <p className="mt-1 max-w-md text-xs text-muted">
                    Performance trajectories populate automatically from real validation logs in Training &amp; Experiments. Illustrative metrics are never fabricated.
                  </p>
                </div>
              )}
            </Section>

            <Section
              title="Active Champion"
              description={d?.active_model ? d.active_model.version : "Validation split summary"}
              actions={
                d?.active_model && <StatusBadge status="active" label="Champion" />
              }
            >
              {dash.isPending ? (
                <Skeleton className="h-52" />
              ) : d?.active_model ? (
                <div className="flex flex-col items-center">
                  <DiceGauge
                    value={activeDice}
                    label="Val. Dice (FG)"
                    sublabel={
                      activeIoU != null
                        ? `Val. IoU: ${formatNumber(activeIoU)} · Dataset ${d.active_model.dataset_version}`
                        : `Dataset ${d.active_model.dataset_version}`
                    }
                  />
                  <p className="mt-2 rounded-lg bg-porcelain px-3 py-1.5 text-center text-[11px] text-muted">
                    Measured on research validation split ({d.active_model.architecture}). Not clinical performance.
                  </p>
                </div>
              ) : (
                <div className="flex h-52 flex-col items-center justify-center text-center">
                  <DiceGauge value={null} label="Unavailable" />
                  <p className="text-xs text-muted">Activate a validated model to display its metrics.</p>
                </div>
              )}
            </Section>
          </div>

          {/* Row 3: Recent Activity + Recent OCT Previews & System Health */}
          <div className="grid gap-6 xl:grid-cols-[minmax(0,1.45fr)_minmax(0,1fr)]">
            <Section
              title="Recent Activity"
              description="Latest audited actions across segmentation, annotations and models"
              flush
              actions={
                can("audit:read") && (
                  <Link to="/audit" className="text-xs font-semibold text-violet hover:underline">
                    Audit logs
                  </Link>
                )
              }
            >
              {dash.isPending ? (
                <div className="space-y-3 p-5">
                  <Skeleton className="h-10" />
                  <Skeleton className="h-10" />
                  <Skeleton className="h-10" />
                </div>
              ) : filteredActivity.length > 0 ? (
                <ol className="divide-y divide-line">
                  {filteredActivity.slice(0, 7).map((a) => (
                    <li key={a.seq} className="flex items-center gap-3.5 px-5 py-3 text-sm transition-colors hover:bg-porcelain/70">
                      <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-lavender text-violet">
                        {a.object_type === "annotation" ? (
                          <CheckCircle2 size={15} />
                        ) : a.object_type === "model" ? (
                          <Boxes size={15} />
                        ) : a.object_type === "dataset" ? (
                          <Database size={15} />
                        ) : (
                          <Activity size={15} />
                        )}
                      </span>
                      <div className="min-w-0 flex-1">
                        <p className="truncate font-medium text-ink">
                          {humanAction(a.action)}{" "}
                          <span className="font-mono text-xs font-normal text-muted">{a.object_id.slice(0, 14)}</span>
                        </p>
                        <p className="text-xs text-muted">by {a.actor}</p>
                      </div>
                      <span className="shrink-0 text-xs text-faint" title={formatDateTime(a.ts)}>
                        {formatRelative(a.ts)}
                      </span>
                    </li>
                  ))}
                </ol>
              ) : (
                <p className="px-5 py-8 text-center text-sm text-muted">No recorded activity in this time range.</p>
              )}
            </Section>

            <div className="flex flex-col gap-6">
              {/* Recent OCT Scan Preview Card */}
              <Section
                title="Recent OCT Scans"
                actions={
                  <Link to="/images" className="text-xs font-semibold text-violet hover:underline">
                    All scans
                  </Link>
                }
              >
                {dash.isPending ? (
                  <Skeleton className="h-36" />
                ) : latestScan ? (
                  <div className="flex flex-col gap-3">
                    <Link to={`/images/${latestScan.image_id}`} className="group block">
                      <ScanThumb imageId={latestScan.image_id} label={latestScan.case_label} />
                    </Link>
                    <ul className="divide-y divide-line">
                      {d?.recent_images.slice(0, 3).map((img) => (
                        <li key={img.image_id}>
                          <Link
                            to={`/images/${img.image_id}`}
                            className="group flex items-center justify-between gap-3 py-2 text-sm transition-colors hover:text-violet"
                          >
                            <div className="min-w-0">
                              <span className="block truncate font-medium text-ink group-hover:text-violet">{img.case_label}</span>
                              <span className="tabular text-xs text-muted">
                                {img.shape[0]} B-scans · {img.shape[1]} × {img.shape[2]} px
                              </span>
                            </div>
                            <span className="flex shrink-0 items-center gap-1 text-xs text-faint">
                              {formatRelative(img.created_at)}
                              <ChevronRight size={14} />
                            </span>
                          </Link>
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : (
                  <p className="py-4 text-sm text-muted">No OCT scans uploaded yet. Upload a volume to open it in the OCT Workspace.</p>
                )}
              </Section>

              {/* Training, Reviews & Compute Health */}
              <Section title="Training &amp; System Status">
                <div className="grid grid-cols-2 gap-3">
                  <Link
                    to="/reviews"
                    className="flex flex-col gap-1 rounded-xl border border-line bg-porcelain/70 p-3 transition-colors hover:border-violet/30"
                  >
                    <span className="flex items-center gap-1.5 text-xs font-medium text-muted">
                      <ClipboardCheck size={14} className="text-amber" />
                      Pending Reviews
                    </span>
                    <span className="tabular text-lg font-bold text-ink">{d?.counts.awaiting_review ?? "—"}</span>
                  </Link>
                  <Link
                    to="/training"
                    className="flex flex-col gap-1 rounded-xl border border-line bg-porcelain/70 p-3 transition-colors hover:border-violet/30"
                  >
                    <span className="flex items-center gap-1.5 text-xs font-medium text-muted">
                      <Cpu size={14} className="text-violet" />
                      Training Jobs
                    </span>
                    <span className="tabular text-lg font-bold text-ink">
                      {d ? `${d.counts.jobs_running} run · ${d.counts.jobs_queued} q` : "—"}
                    </span>
                  </Link>
                </div>
                {can("job:read") && (
                  <div className="mt-3 flex items-center justify-between rounded-xl border border-line bg-surface px-3.5 py-2.5 text-xs">
                    <span className="font-medium text-ink-2">
                      GPU: {compute.data?.gpu.available ? compute.data.gpu.name : "Not detected"}
                    </span>
                    <StatusBadge
                      status={compute.data?.worker?.alive ? "active" : "stopped"}
                      label={compute.data?.worker?.alive ? "Worker Online" : "Worker Idle"}
                    />
                  </div>
                )}
              </Section>
            </div>
          </div>
        </div>
      )}
    </Page>
  );
}
