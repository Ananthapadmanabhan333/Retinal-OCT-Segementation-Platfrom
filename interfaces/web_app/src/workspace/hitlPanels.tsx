import { useState } from "react";
import { Button, Checkbox, Input, Notice, Select, StatusBadge } from "@/components/ui";
import { ApiError } from "@/lib/api";
import { formatDateTime, formatNumber } from "@/lib/format";
import { colourAt, type Band, type ColormapName } from "@/lib/labels";
import { useComparison, useHistory } from "@/lib/queries";
import type { Annotation, QualityWarning, ReviewRegions } from "@/lib/schemas";
import { PanelCard } from "./panels";

export type Region = { bscan: number; x0: number; x1: number; y0?: number; y1?: number; label: string; colour: string };
const KIND_TEXT: Record<string, string> = {
  layer_order: "Layers out of anatomical order",
  fragmented_band: "Layer interrupted by another layer",
};

// --- Regions requiring expert review -----------------------------------------------------------
export function RegionsPanel({
  data,
  loading,
  error,
  top,
  setTop,
  colormap,
  onSelect,
  selected,
}: {
  data: ReviewRegions | undefined;
  loading: boolean;
  error: unknown;
  top: number;
  setTop: (n: number) => void;
  colormap: ColormapName;
  onSelect: (r: Region) => void;
  selected: Region | null;
}) {
  if (loading) {
    return (
      <PanelCard title="Regions Requiring Expert Review">
        <p className="text-xs text-muted">Analyzing anatomical continuity and uncertainty hotspots…</p>
      </PanelCard>
    );
  }
  if (error) {
    return (
      <PanelCard title="Regions Requiring Expert Review">
        <Notice tone="danger">{error instanceof ApiError ? error.userMessage : "Regions could not be computed."}</Notice>
      </PanelCard>
    );
  }
  if (!data) return null;

  const isSel = (r: Region) => selected?.bscan === r.bscan && selected.x0 === r.x0 && selected.label === r.label;
  return (
    <div className="flex flex-col gap-4">
      <PanelCard
        title="Anatomical Rule Findings"
        aside={<span className="tabular rounded-full bg-danger-wash px-2 py-0.5 text-[11px] font-semibold text-danger">{data.anatomical_findings_total}</span>}
      >
        {data.anatomical_findings.length > 0 ? (
          <ul className="flex max-h-48 flex-col gap-1 overflow-y-auto">
            {data.anatomical_findings.slice(0, 60).map((f, i) => {
              const r: Region = { bscan: f.bscan, x0: f.x0, x1: f.x1, label: KIND_TEXT[f.kind] ?? f.kind, colour: "#E5484D" };
              return (
                <li key={i}>
                  <button
                    type="button"
                    onClick={() => onSelect(r)}
                    className={`flex w-full cursor-pointer items-center gap-2 rounded-lg px-2 py-1.5 text-left text-xs transition-colors ${
                      isSel(r) ? "bg-danger-wash font-semibold text-danger" : "text-ink-2 hover:bg-porcelain"
                    }`}
                  >
                    <span className="h-2 w-2 shrink-0 rounded-full bg-danger" aria-hidden="true" />
                    <span className="flex-1 truncate">{KIND_TEXT[f.kind] ?? f.kind}</span>
                    <span className="tabular shrink-0 text-[11px] text-muted">
                      B{f.bscan + 1} · x{f.x0}–{f.x1 - 1}
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        ) : (
          <p className="text-xs text-ok">No anatomical-order violations detected in this prediction.</p>
        )}
      </PanelCard>

      <PanelCard
        title="High-Uncertainty Regions"
        aside={
          <Select aria-label="Number of regions" value={top} onChange={(e) => setTop(Number(e.target.value))} className="h-7 w-20 text-xs">
            {[5, 10, 20, 50].map((n) => (
              <option key={n} value={n}>
                Top {n}
              </option>
            ))}
          </Select>
        }
      >
        <ol className="flex max-h-60 flex-col gap-1 overflow-y-auto">
          {data.uncertainty_ranking.map((u, i) => {
            const r: Region = { bscan: u.bscan, x0: u.x0, x1: u.x1, y0: u.y0, y1: u.y1, label: `Uncertainty rank ${i + 1}`, colour: "#F3A53B" };
            return (
              <li key={i}>
                <button
                  type="button"
                  onClick={() => onSelect(r)}
                  className={`flex w-full cursor-pointer items-center gap-2 rounded-lg px-2 py-1.5 text-left text-xs transition-colors ${
                    isSel(r) ? "bg-lavender font-semibold text-violet" : "text-ink-2 hover:bg-porcelain"
                  }`}
                >
                  <span className="tabular w-4 text-[11px] text-muted">{i + 1}</span>
                  <span
                    className="h-2.5 w-2.5 shrink-0 rounded-[2px]"
                    style={{ background: colourAt(colormap, Math.min(1, u.score / Math.max(0.001, data.uncertainty_ranking[0]!.score))) }}
                    aria-hidden="true"
                  />
                  <span className="flex-1 truncate">
                    B-scan {u.bscan + 1}, cols {u.x0}–{u.x1 - 1}
                  </span>
                  <span className="tabular font-semibold text-ink">{u.score.toFixed(3)}</span>
                </button>
              </li>
            );
          })}
        </ol>
        <p className="mt-2.5 text-[11px] text-muted">
          {data.note} ({data.segment_width_px}px columns, {data.segments_ranked} ranked)
        </p>
      </PanelCard>
    </div>
  );
}

// --- Screen 6: Comparison Metrics Panel ---------------------------------------------------------
export type ShowMode = "corrected" | "original" | "diff";

export function ComparePanel({
  annotation,
  bands,
  onSelect,
  unsaved,
  planeAgreement,
}: {
  annotation: Annotation | undefined;
  bands: Band[];
  onSelect: (k: number) => void;
  unsaved: number[];
  planeAgreement: { overallDice: number | null; overallIoU: number | null; changedPixels: number } | null;
}) {
  const [against, setAgainst] = useState<"original" | "parent">("original");
  const cmp = useComparison(annotation?.annotation_id ?? null, against);

  if (!annotation) {
    return (
      <PanelCard title="Comparison Metrics">
        <p className="text-xs text-muted">
          Select an expert annotation version in the workspace header (or save a correction under Annotation) to compare it against the original AI prediction.
          {unsaved.length > 0 && ` You currently have unsaved edits on B-scans ${unsaved.map((k) => k + 1).join(", ")}.`}
        </p>
      </PanelCard>
    );
  }

  const d = cmp.data;
  const boundaryName = (j: number) => `${bands[j]?.name ?? j} ↔ ${bands[j + 1]?.name ?? j + 1}`;

  return (
    <div className="flex flex-col gap-4">
      <PanelCard
        title="Comparison Metrics"
        aside={
          <Select aria-label="Compare against" value={against} onChange={(e) => setAgainst(e.target.value as "original" | "parent")} className="h-7 w-36 text-xs">
            <option value="original">vs AI prediction</option>
            <option value="parent" disabled={!annotation.parent_annotation_id}>
              vs previous rev.
            </option>
          </Select>
        }
      >
        {unsaved.length > 0 && (
          <Notice tone="warning" className="mb-3">
            Unsaved edits are excluded until saved as a revision.
          </Notice>
        )}

        {cmp.isPending ? (
          <p className="text-xs text-muted">Calculating volume agreement and boundary error…</p>
        ) : cmp.error ? (
          <Notice tone="danger">{cmp.error instanceof ApiError ? cmp.error.userMessage : "Comparison failed."}</Notice>
        ) : d ? (
          <div className="flex flex-col gap-4">
            {/* Summary agreement metrics */}
            <div className="divide-y divide-line rounded-xl border border-line bg-porcelain/70 px-3.5 py-1">
              <div className="flex items-center justify-between py-2 text-xs">
                <span className="text-muted">B-scan Agreement Dice</span>
                <span className="tabular font-bold text-ink">{formatNumber(planeAgreement?.overallDice, 4)}</span>
              </div>
              <div className="flex items-center justify-between py-2 text-xs">
                <span className="text-muted">B-scan Agreement IoU</span>
                <span className="tabular font-bold text-violet">{formatNumber(planeAgreement?.overallIoU, 4)}</span>
              </div>
              <div className="flex items-center justify-between py-2 text-xs">
                <span className="text-muted">Changed Pixels (Volume)</span>
                <span className="tabular rounded-full bg-ok-wash px-2 py-0.5 font-semibold text-ok">
                  {d.changed_pixels.toLocaleString()} ({(d.changed_fraction * 100).toFixed(2)}%)
                </span>
              </div>
            </div>

            {Object.keys(d.per_bscan_changed).length > 0 && (
              <div>
                <p className="mb-1.5 text-[11px] font-semibold text-muted">Edited B-scans (click to inspect)</p>
                <div className="flex flex-wrap gap-1.5">
                  {Object.entries(d.per_bscan_changed).map(([k, n]) => (
                    <button
                      key={k}
                      type="button"
                      onClick={() => onSelect(Number(k))}
                      className="tabular cursor-pointer rounded-md bg-lavender px-2 py-0.5 text-[11px] font-semibold text-violet hover:bg-violet/15"
                      title={`${n} changed pixels`}
                    >
                      B{Number(k) + 1}: {n} px
                    </button>
                  ))}
                </div>
              </div>
            )}

            <div>
              <p className="mb-1.5 text-[11px] font-semibold text-muted">Layer-wise Dice Agreement (1.0 = identical)</p>
              <table className="w-full text-xs">
                <tbody>
                  {bands.map((b) => (
                    <tr key={b.band} className="border-b border-line last:border-0">
                      <td className="py-1.5 pr-2">
                        <span className="mr-2 inline-block h-2.5 w-2.5 rounded-[2px]" style={{ background: b.colour }} />
                        <span className="text-ink-2">{b.name}</span>
                      </td>
                      <td className="tabular py-1.5 text-right font-semibold text-ink">
                        {formatNumber(d.dice_per_band[String(b.band)], 4)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div>
              <p className="mb-1.5 text-[11px] font-semibold text-muted">Boundary Error / Shift (pixels)</p>
              <table className="w-full text-xs">
                <thead>
                  <tr className="border-b border-line text-[11px] text-muted">
                    <th className="py-1 text-left font-medium">Boundary</th>
                    <th className="py-1 text-right font-medium">Mean</th>
                    <th className="py-1 text-right font-medium">Max</th>
                    <th className="py-1 text-right font-medium">Cols</th>
                  </tr>
                </thead>
                <tbody>
                  {d.boundary_shift.map((s) => (
                    <tr key={s.boundary} className="border-b border-line last:border-0">
                      <td className="max-w-36 truncate py-1.5 pr-2 text-[11px] text-ink-2" title={boundaryName(s.boundary)}>
                        {boundaryName(s.boundary)}
                      </td>
                      <td className="tabular py-1.5 text-right font-medium text-ink">{formatNumber(s.mean_px, 2)}</td>
                      <td className="tabular py-1.5 text-right font-medium text-ink">{formatNumber(s.max_px, 0)}</td>
                      <td className="tabular py-1.5 text-right text-muted">{s.columns_moved}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        ) : null}
      </PanelCard>
    </div>
  );
}

// --- Quality, history, pseudonym ---------------------------------------------------------------
export function QualityReport({ warnings, blocking, onSelect }: { warnings: QualityWarning[]; blocking: string[]; onSelect: (k: number) => void }) {
  if (!warnings.length && !blocking.length) return <p className="text-xs font-medium text-ok">All anatomical QC checks passed.</p>;
  return (
    <ul className="flex flex-col gap-2">
      {warnings.map((w) => (
        <li key={w.code} className="rounded-lg border border-amber/30 bg-amber-wash px-3 py-2 text-xs">
          <p className="font-medium text-ink">{w.message}</p>
          <p className="mt-1 flex flex-wrap gap-1.5 text-[11px] text-muted">
            {w.bscans.slice(0, 12).map((k) => (
              <button key={k} type="button" onClick={() => onSelect(k)} className="cursor-pointer font-medium text-violet underline">
                B-scan {k + 1}
              </button>
            ))}
            {w.bscans.length > 12 && <span>+{w.bscans.length - 12} more</span>}
          </p>
        </li>
      ))}
    </ul>
  );
}

export function VersionHistory({ annotationId, onOpen }: { annotationId: string; onOpen: (aid: string) => void }) {
  const h = useHistory(annotationId);
  if (h.isPending) return <p className="text-xs text-muted">Loading revision history…</p>;
  if (h.error || !h.data) return <p className="text-xs text-muted">History unavailable.</p>;
  const d = h.data;
  const all = [...d.revisions, ...d.later_revisions.map((r) => ({ ...r, is_selected: false }))];
  return (
    <ol className="flex flex-col gap-1 border-l-2 border-line pl-3">
      {d.original_prediction && (
        <li className="relative py-1 text-xs">
          <span className="absolute top-2.5 -left-[17px] h-2 w-2 rounded-full bg-faint ring-2 ring-surface" />
          <span className="font-semibold text-ink">AI Prediction</span>
          <span className="block text-[11px] text-muted">
            {d.original_prediction.model_version} · {formatDateTime(d.original_prediction.created_at)}
          </span>
        </li>
      )}
      {all.map((r) => (
        <li key={r.annotation_id} className="relative">
          <span
            className={`absolute top-2.5 -left-[17px] h-2 w-2 rounded-full ring-2 ring-surface ${
              r.ground_truth ? "bg-ok" : r.is_selected ? "bg-violet" : "bg-faint"
            }`}
          />
          <button
            type="button"
            onClick={() => onOpen(r.annotation_id)}
            className={`w-full cursor-pointer rounded-lg px-2 py-1.5 text-left transition-colors ${
              r.is_selected ? "bg-lavender" : "hover:bg-porcelain"
            }`}
          >
            <span className="flex items-center justify-between gap-2 text-xs">
              <span className="font-semibold text-ink">Revision {r.revision ?? "?"}</span>
              <StatusBadge status={r.status} />
            </span>
            <span className="mt-0.5 block text-[11px] text-muted">
              {r.author_name ?? r.author} · {formatDateTime(r.created_at)}
              {r.ground_truth && " · Ground truth"}
            </span>
          </button>
        </li>
      ))}
    </ol>
  );
}

export function SubjectEditor({
  current,
  canAssign,
  onSave,
}: {
  current: string | null;
  canAssign: boolean;
  onSave: (pseudonym: string, reason: string) => Promise<void>;
}) {
  const [value, setValue] = useState("");
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState(false);
  return (
    <div className="flex flex-col gap-3 text-xs">
      <p className="text-ink-2">
        {current ? (
          <>
            Assigned pseudonym: <span className="rounded bg-lavender px-2 py-0.5 font-mono font-semibold text-violet">{current}</span>
          </>
        ) : (
          "No patient pseudonym assigned. Corrections of this scan require a pseudonym before entering the incremental learning queue."
        )}
      </p>
      {canAssign && !editing && (
        <div>
          <Button size="sm" variant="secondary" onClick={() => setEditing(true)}>
            {current ? "Update pseudonym" : "Assign pseudonym"}
          </Button>
        </div>
      )}
      {editing && (
        <form
          className="flex flex-col gap-2.5"
          onSubmit={async (e) => {
            e.preventDefault();
            setBusy(true);
            setError(null);
            try {
              await onSave(value.trim(), reason.trim());
              setEditing(false);
              setValue("");
              setReason("");
            } catch (err) {
              setError(err instanceof ApiError ? err.userMessage : "Could not save pseudonym.");
            } finally {
              setBusy(false);
            }
          }}
        >
          <Input aria-label="Patient pseudonym" placeholder="Study pseudonym, e.g. SUBJ-0042" value={value} onChange={(e) => setValue(e.target.value)} />
          {current && <Input aria-label="Reason for the change" placeholder="Reason for update" value={reason} onChange={(e) => setReason(e.target.value)} />}
          <p className="text-[11px] text-muted">Never enter direct patient identifiers. Previous values remain in the audit log.</p>
          {error && <p className="text-xs font-medium text-danger">{error}</p>}
          <div className="flex gap-2">
            <Button size="sm" variant="primary" type="submit" busy={busy} disabled={value.trim().length < 3 || (!!current && !reason.trim())}>
              Save
            </Button>
            <Button size="sm" variant="secondary" onClick={() => setEditing(false)}>
              Cancel
            </Button>
          </div>
        </form>
      )}
    </div>
  );
}

export function AcknowledgeWarnings({ checked, onChange }: { checked: boolean; onChange: (v: boolean) => void }) {
  return (
    <Checkbox checked={checked} onChange={(e) => onChange(e.target.checked)} label="I reviewed these quality warnings" description="Recorded with your submission." />
  );
}
