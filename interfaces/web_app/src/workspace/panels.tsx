import {
  Brush,
  Crosshair,
  Eraser,
  Eye,
  EyeOff,
  Hand,
  MinusCircle,
  PlusCircle,
  Redo2,
  RotateCcw,
  Sparkles,
  Spline,
  Undo2,
} from "lucide-react";
import { useState, type ReactNode } from "react";
import { Button, Checkbox, Dialog, Histogram, KeyValue, Notice, Select, Slider, StatusBadge, Switch, Textarea } from "@/components/ui";
import { formatDateTime, formatNumber, shortHash } from "@/lib/format";
import { colormapCss, colourAt, type Band, type ColormapName } from "@/lib/labels";
import type { Annotation, ImageDetail, Prediction } from "@/lib/schemas";
import type { Plane } from "./data";
import { AcknowledgeWarnings, QualityReport, SubjectEditor, VersionHistory } from "./hitlPanels";
import type { Tool } from "./Viewer";

export function PanelCard({ title, children, aside }: { title: string; children: ReactNode; aside?: ReactNode }) {
  return (
    <section className="dicnn-card overflow-hidden">
      <div className="flex items-center justify-between gap-2 border-b border-line px-4 py-3">
        <h3 className="text-sm font-semibold text-ink">{title}</h3>
        {aside}
      </div>
      <div className="p-4">{children}</div>
    </section>
  );
}

// --- Screen 3: Segmentation Layers & Performance Panel -------------------------------------------
export type SourceOption = { value: string; label: string };

export function LayersPanel({
  bands,
  visible,
  setVisible,
  fill,
  setFill,
  outline,
  setOutline,
  opacity,
  setOpacity,
  plane,
  axialUm,
  prediction,
}: {
  bands: Band[];
  visible: Record<number, boolean>;
  setVisible: (v: Record<number, boolean>) => void;
  fill: boolean;
  setFill: (v: boolean) => void;
  outline: boolean;
  setOutline: (v: boolean) => void;
  opacity: number;
  setOpacity: (v: number) => void;
  plane: Plane | undefined;
  axialUm: number | null;
  prediction: Prediction | undefined;
}) {
  const thickness = plane ? layerThickness(plane, bands) : null;
  const visibleCount = bands.filter((b) => visible[b.band]).length;
  const metrics = prediction?.metadata.model.validation_metrics ?? {};
  const valDice = metrics.val_dice_fg ?? null;
  const valIoU = metrics.val_iou_fg ?? null;
  const classDiceEntries = Object.entries(metrics).filter(([k]) => /^val_dice_c\d+$/.test(k));

  return (
    <div className="flex flex-col gap-4">
      <PanelCard
        title="Segmentation Layers"
        aside={
          <span className="tabular text-xs font-medium text-muted">
            {visibleCount} / {bands.length} visible
          </span>
        }
      >
        <div className="mb-3 flex items-center justify-between gap-2">
          <span className="text-[11px] text-muted">Dynamic ontology ({prediction?.metadata.model.ontology_version ?? "default"})</span>
          <div className="flex gap-1.5">
            <button
              type="button"
              onClick={() => setVisible(Object.fromEntries(bands.map((b) => [b.band, true])))}
              className="cursor-pointer rounded-md bg-lavender px-2 py-0.5 text-[11px] font-semibold text-violet hover:bg-violet/15"
            >
              Show all
            </button>
            <button
              type="button"
              onClick={() => setVisible(Object.fromEntries(bands.map((b) => [b.band, false])))}
              className="cursor-pointer rounded-md bg-wash px-2 py-0.5 text-[11px] font-semibold text-ink-2 hover:bg-line"
            >
              Hide all
            </button>
          </div>
        </div>
        <ul className="divide-y divide-line">
          {bands.map((b) => {
            const on = !!visible[b.band];
            return (
              <li key={b.band} className="flex items-center gap-2.5 py-2">
                <span className="h-3.5 w-3.5 shrink-0 rounded-[4px] shadow-xs" style={{ background: b.colour }} aria-hidden="true" />
                <div className="min-w-0 flex-1">
                  <span className={`block truncate text-xs font-medium ${on ? "text-ink" : "text-muted line-through"}`}>{b.name}</span>
                </div>
                <span className="tabular shrink-0 text-[11px] text-muted" title="Mean thickness on this B-scan">
                  {thickness?.[b.band] != null ? (axialUm ? `${Math.round(thickness[b.band]! * axialUm)} µm` : `${thickness[b.band]!.toFixed(1)} px`) : "—"}
                </span>
                <button
                  type="button"
                  aria-label={`${on ? "Hide" : "Show"} ${b.name}`}
                  onClick={() => setVisible({ ...visible, [b.band]: !on })}
                  className={`inline-flex h-7 w-7 shrink-0 cursor-pointer items-center justify-center rounded-lg transition-colors ${
                    on ? "bg-lavender text-violet hover:bg-violet/15" : "bg-wash text-faint hover:text-ink-2"
                  }`}
                >
                  {on ? <Eye size={14} /> : <EyeOff size={14} />}
                </button>
              </li>
            );
          })}
        </ul>
        <div className="mt-4 flex flex-col gap-3 border-t border-line pt-3.5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-ink">Layer Fill</span>
            <Switch label="Fill layers" checked={fill} onChange={setFill} />
          </div>
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-ink">Layer Boundaries</span>
            <Switch label="Show boundaries" checked={outline} onChange={setOutline} />
          </div>
          <Slider label="Overlay Opacity" value={opacity} min={0} max={1} step={0.05} onChange={setOpacity} format={(v) => `${Math.round(v * 100)}%`} />
        </div>
      </PanelCard>

      <PanelCard title="Prediction &amp; Performance">
        {prediction ? (
          <div className="flex flex-col gap-3">
            <div className="grid grid-cols-2 gap-2.5">
              <div className="rounded-xl bg-ok-wash/70 p-3">
                <span className="block text-[11px] font-medium text-ink-2">Val. Dice (FG)</span>
                <span className="tabular mt-0.5 block text-lg font-bold text-ok">{formatNumber(valDice)}</span>
              </div>
              <div className="rounded-xl bg-lavender p-3">
                <span className="block text-[11px] font-medium text-ink-2">Val. IoU (FG)</span>
                <span className="tabular mt-0.5 block text-lg font-bold text-violet">{formatNumber(valIoU)}</span>
              </div>
            </div>
            {classDiceEntries.length > 0 && (
              <div className="flex flex-col gap-1.5 border-t border-line pt-2.5">
                <span className="text-[11px] font-semibold text-muted">Validation Dice per class</span>
                {classDiceEntries.map(([key, val]) => {
                  const idx = Number(key.replace("val_dice_c", ""));
                  const band = bands.find((b) => b.band === idx);
                  return (
                    <div key={key} className="flex items-center justify-between text-xs">
                      <span className="flex items-center gap-2 truncate text-ink-2">
                        {band && <span className="h-2.5 w-2.5 shrink-0 rounded-[2px]" style={{ background: band.colour }} />}
                        <span className="truncate">{band?.name ?? `Class ${idx}`}</span>
                      </span>
                      <span className="tabular font-semibold text-ink">{formatNumber(val)}</span>
                    </div>
                  );
                })}
              </div>
            )}
            <div className="flex items-center justify-between border-t border-line pt-2.5 text-xs text-muted">
              <span>MC samples: <strong className="text-ink">{prediction.n_samples}</strong></span>
              <span>Inference: <strong className="text-ink">{prediction.metadata.inference_seconds.toFixed(2)}s</strong></span>
            </div>
            <p className="text-[11px] text-faint">Model validation split metrics — not per-scan ground-truth accuracy.</p>
          </div>
        ) : (
          <p className="text-xs text-muted">Run segmentation to inspect model output and validation metrics.</p>
        )}
      </PanelCard>
    </div>
  );
}

function layerThickness(plane: Plane, bands: Band[]): Record<number, number | null> {
  const out: Record<number, number | null> = {};
  for (const b of bands) {
    let sum = 0;
    let cols = 0;
    for (let x = 0; x < plane.width; x++) {
      let n = 0;
      for (let y = 0; y < plane.height; y++) if (plane.values[y * plane.width + x] === b.band + 1) n++;
      if (n) {
        sum += n;
        cols++;
      }
    }
    out[b.band] = cols ? sum / cols : null;
  }
  return out;
}

// --- Screen 4: Uncertainty Analysis Panel -------------------------------------------------------
export function UncertaintyPanel({
  prediction,
  show,
  setShow,
  kind,
  setKind,
  colormap,
  setColormap,
  opacity,
  setOpacity,
  threshold,
  setThreshold,
  probe,
  k,
  onSelect,
  highUncPercent,
  regionsCount,
}: {
  prediction: Prediction | undefined;
  show: boolean;
  setShow: (v: boolean) => void;
  kind: string;
  setKind: (v: string) => void;
  colormap: ColormapName;
  setColormap: (v: ColormapName) => void;
  opacity: number;
  setOpacity: (v: number) => void;
  threshold: number;
  setThreshold: (v: number) => void;
  probe: number | null;
  k: number;
  onSelect: (k: number) => void;
  highUncPercent: number | null;
  regionsCount: number | null;
}) {
  if (!prediction) {
    return (
      <PanelCard title="Uncertainty Analysis">
        <p className="text-xs text-muted">Run segmentation with Monte Carlo Dropout to inspect predictive uncertainty maps.</p>
      </PanelCard>
    );
  }
  const meta = prediction.metadata;
  const row = meta.per_bscan[k];
  const ranked = meta.per_bscan
    .filter((r) => r.retina_mean_entropy != null)
    .sort((a, b) => b.retina_mean_entropy! - a.retina_mean_entropy!)
    .slice(0, 5);

  return (
    <div className="flex flex-col gap-4">
      <PanelCard
        title="Uncertainty Analysis"
        aside={<Switch label="Show uncertainty overlay" checked={show} onChange={setShow} />}
      >
        <div className="flex flex-col gap-4">
          <div className="divide-y divide-line rounded-xl border border-line bg-porcelain/70 px-3.5 py-1">
            <div className="flex items-center justify-between py-2 text-xs">
              <span className="text-muted">Mean Uncertainty (Retina)</span>
              <span className="tabular font-bold text-ink">{formatNumber(row?.retina_mean_entropy)}</span>
            </div>
            <div className="flex items-center justify-between py-2 text-xs">
              <span className="text-muted">High Uncertainty Area</span>
              <span className="tabular font-bold text-violet">
                {highUncPercent != null ? `${highUncPercent.toFixed(1)}%` : "—"}
              </span>
            </div>
            <div className="flex items-center justify-between py-2 text-xs">
              <span className="text-muted">Regions to Review</span>
              <span className="tabular font-bold text-amber">{regionsCount != null ? regionsCount : "—"}</span>
            </div>
            <div className="flex items-center justify-between py-2 text-xs">
              <span className="text-muted">Cursor Probe</span>
              <span className="tabular font-semibold text-ink">{probe == null ? "—" : formatNumber(probe)}</span>
            </div>
          </div>

          <Slider
            label="Uncertainty Threshold"
            value={threshold}
            min={0}
            max={0.9}
            step={0.05}
            onChange={setThreshold}
            format={(v) => v.toFixed(2)}
          />
          <Slider
            label="Overlay Opacity"
            value={opacity}
            min={0.1}
            max={1}
            step={0.05}
            onChange={setOpacity}
            format={(v) => `${Math.round(v * 100)}%`}
          />

          <div className="grid grid-cols-2 gap-2.5">
            <Select aria-label="Uncertainty measure" value={kind} onChange={(e) => setKind(e.target.value)}>
              <option value="entropy">Predictive Entropy</option>
              <option value="mutual_information">Mutual Information</option>
            </Select>
            <Select aria-label="Colour map" value={colormap} onChange={(e) => setColormap(e.target.value as ColormapName)}>
              <option value="magma">Magma</option>
              <option value="viridis">Viridis</option>
            </Select>
          </div>

          <div>
            <div className="h-2.5 rounded-full" style={{ background: colormapCss(colormap) }} aria-hidden="true" />
            <div className="mt-1 flex justify-between text-[11px] text-muted">
              <span>Low (0.0)</span>
              <span>High (1.0)</span>
            </div>
          </div>

          <p className="text-[11px] leading-relaxed text-muted">
            Computed across {prediction.n_samples} Monte Carlo Dropout passes. Threshold filters display only; it is not a validated clinical flagging cutoff.
          </p>
        </div>
      </PanelCard>

      {meta.entropy_histogram_retina && (
        <PanelCard title="Retinal Uncertainty Distribution">
          <div className="text-ink-2">
            <Histogram
              title="Histogram of normalised entropy in retinal pixels"
              counts={meta.entropy_histogram_retina.counts}
              edges={meta.entropy_histogram_retina.edges}
              colour={(v) => colourAt(colormap, v)}
            />
          </div>
        </PanelCard>
      )}

      <PanelCard title="Most Uncertain B-scans">
        <ol className="flex flex-col gap-1">
          {ranked.map((r) => (
            <li key={r.bscan}>
              <button
                type="button"
                onClick={() => onSelect(r.bscan)}
                className={`flex w-full cursor-pointer items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-left text-xs transition-colors ${
                  r.bscan === k ? "bg-lavender font-semibold text-violet" : "text-ink-2 hover:bg-porcelain"
                }`}
              >
                <span className="h-2.5 w-2.5 rounded-[3px]" style={{ background: colourAt(colormap, r.retina_mean_entropy!) }} aria-hidden="true" />
                <span className="flex-1">B-scan {r.bscan + 1}</span>
                <span className="tabular font-semibold">{r.retina_mean_entropy!.toFixed(3)}</span>
              </button>
            </li>
          ))}
        </ol>
      </PanelCard>
    </div>
  );
}

// --- Screen 5: Annotation Editor Panel ----------------------------------------------------------
export function AnnotatePanel({
  bands,
  tool,
  setTool,
  activeBand,
  setActiveBand,
  boundary,
  setBoundary,
  radius,
  setRadius,
  canUndo,
  canRedo,
  undo,
  redo,
  revert,
  onSmooth,
  controlPointsCount,
  onApplyPoints,
  onClearPoints,
  edited,
  onSelect,
  note,
  setNote,
  onSave,
  saving,
  canAnnotate,
  baseLabel,
}: {
  bands: Band[];
  boundary: number;
  setBoundary: (j: number) => void;
  tool: Tool;
  setTool: (t: Tool) => void;
  activeBand: number;
  setActiveBand: (b: number) => void;
  radius: number;
  setRadius: (r: number) => void;
  canUndo: boolean;
  canRedo: boolean;
  undo: () => void;
  redo: () => void;
  revert: () => void;
  onSmooth: () => void;
  controlPointsCount: number;
  onApplyPoints: () => void;
  onClearPoints: () => void;
  edited: number[];
  onSelect: (k: number) => void;
  note: string;
  setNote: (v: string) => void;
  onSave: () => void;
  saving: boolean;
  canAnnotate: boolean;
  baseLabel: string;
}) {
  if (!canAnnotate) {
    return (
      <PanelCard title="Annotation Tools">
        <p className="text-xs text-muted">Your account role has read-only access to segmentations and cannot create expert corrections.</p>
      </PanelCard>
    );
  }

  const tools: { id: Tool; label: string; key: string; icon: ReactNode }[] = [
    { id: "boundary", label: "Boundary Edit", key: "M", icon: <Spline size={15} /> },
    { id: "add_point", label: "Add Point", key: "P", icon: <PlusCircle size={15} /> },
    { id: "delete_point", label: "Delete Point", key: "D", icon: <MinusCircle size={15} /> },
    { id: "brush", label: "Paint Layer", key: "B", icon: <Brush size={15} /> },
    { id: "erase", label: "Erase", key: "E", icon: <Eraser size={15} /> },
    { id: "pan", label: "Pan / Inspect", key: "H", icon: <Hand size={15} /> },
    { id: "probe", label: "Pixel Probe", key: "I", icon: <Crosshair size={15} /> },
  ];

  return (
    <div className="flex flex-col gap-4">
      <PanelCard title="Annotation Tools">
        <div className="flex flex-col gap-1.5" role="radiogroup" aria-label="Editing tool">
          {tools.map((t) => {
            const active = tool === t.id;
            return (
              <button
                key={t.id}
                type="button"
                role="radio"
                aria-checked={active}
                onClick={() => setTool(t.id)}
                className={`flex w-full cursor-pointer items-center gap-2.5 rounded-xl px-3 py-2 text-left text-xs font-semibold transition-all ${
                  active
                    ? "bg-lavender text-violet ring-1 ring-violet/30"
                    : "text-ink-2 hover:bg-porcelain hover:text-ink"
                }`}
              >
                <span className={active ? "text-violet" : "text-muted"}>{t.icon}</span>
                <span className="flex-1">{t.label}</span>
                <kbd className="rounded bg-surface px-1.5 py-0.5 font-mono text-[10px] text-muted ring-1 ring-line">{t.key}</kbd>
              </button>
            );
          })}

          <button
            type="button"
            onClick={onSmooth}
            className="flex w-full cursor-pointer items-center gap-2.5 rounded-xl px-3 py-2 text-left text-xs font-semibold text-ink-2 transition-colors hover:bg-lavender/60 hover:text-violet"
          >
            <Sparkles size={15} className="text-violet" />
            <span className="flex-1">Smooth Selected Boundary</span>
          </button>
        </div>

        {(tool === "add_point" || tool === "delete_point") && (
          <div className="mt-3 rounded-xl border border-violet/20 bg-lavender/50 p-3 text-xs">
            <p className="font-medium text-ink">
              {tool === "add_point"
                ? "Click along the target boundary on the OCT canvas to place control points."
                : "Click near any control point on the OCT canvas to remove it."}
            </p>
            <div className="mt-2 flex items-center justify-between gap-2">
              <span className="tabular text-muted">{controlPointsCount} point{controlPointsCount === 1 ? "" : "s"} placed</span>
              <div className="flex gap-1.5">
                <Button size="sm" variant="secondary" disabled={!controlPointsCount} onClick={onClearPoints}>
                  Clear
                </Button>
                <Button size="sm" variant="primary" disabled={!controlPointsCount} onClick={onApplyPoints}>
                  Apply Curve
                </Button>
              </div>
            </div>
          </div>
        )}

        <div className="mt-3.5 flex items-center gap-2 border-t border-line pt-3.5">
          <Button size="sm" variant="secondary" icon={<Undo2 size={14} />} onClick={undo} disabled={!canUndo} className="flex-1">
            Undo
          </Button>
          <Button size="sm" variant="secondary" icon={<Redo2 size={14} />} onClick={redo} disabled={!canRedo} className="flex-1">
            Redo
          </Button>
        </div>

        <div className="mt-3.5 border-t border-line pt-3.5">
          {tool === "boundary" || tool === "add_point" || tool === "delete_point" ? (
            <div className="flex flex-col gap-1.5">
              <label htmlFor="boundary-select" className="text-xs font-semibold text-ink">
                Target Boundary
              </label>
              <Select
                id="boundary-select"
                value={boundary}
                onChange={(e) => setBoundary(Number(e.target.value))}
              >
                {bands.slice(0, -1).map((b, j) => (
                  <option key={j} value={j}>
                    {b.name} ↔ {bands[j + 1]!.name}
                  </option>
                ))}
              </Select>
              <p className="text-[11px] text-muted">Only the two adjacent layers change; surrounding layers remain intact.</p>
            </div>
          ) : (
            <div className="flex flex-col gap-3">
              <div className="flex flex-col gap-1.5">
                <label htmlFor="layer-select" className="text-xs font-semibold text-ink">
                  Layer
                </label>
                <Select
                  id="layer-select"
                  value={activeBand}
                  onChange={(e) => {
                    setActiveBand(Number(e.target.value));
                    if (tool !== "erase") setTool("brush");
                  }}
                >
                  {bands.map((b) => (
                    <option key={b.band} value={b.band}>
                      {b.name}
                    </option>
                  ))}
                </Select>
              </div>
              <Slider label="Brush Radius" value={radius} min={1} max={30} step={1} onChange={setRadius} format={(v) => `${v} px`} />
            </div>
          )}
        </div>
      </PanelCard>

      <PanelCard title="Save Expert Correction">
        <div className="flex flex-col gap-3">
          <p className="text-[11px] text-muted">Base: {baseLabel}</p>
          {edited.length > 0 ? (
            <div className="flex flex-wrap gap-1.5">
              {edited.map((k) => (
                <button
                  key={k}
                  type="button"
                  onClick={() => onSelect(k)}
                  className="tabular cursor-pointer rounded-md bg-lavender px-2 py-0.5 text-[11px] font-semibold text-violet hover:bg-violet/15"
                >
                  B-scan {k + 1}
                </button>
              ))}
            </div>
          ) : (
            <p className="text-xs text-muted">No unsaved edits yet. Adjust boundaries or paint layers on the OCT canvas.</p>
          )}
          <Textarea
            aria-label="Correction note for reviewers"
            placeholder="Describe boundary corrections made for expert review…"
            value={note}
            onChange={(e) => setNote(e.target.value)}
            maxLength={2000}
          />
          <div className="flex gap-2">
            <Button size="sm" variant="secondary" icon={<RotateCcw size={13} />} onClick={revert} disabled={!canUndo && !edited.length}>
              Reset
            </Button>
            <Button variant="primary" size="sm" onClick={onSave} busy={saving} disabled={!edited.length} className="flex-1">
              Apply &amp; Save Draft
            </Button>
          </div>
          <p className="text-[11px] text-faint">Creates an immutable new revision. Original AI predictions are preserved.</p>
        </div>
      </PanelCard>
    </div>
  );
}

// --- Metadata & Provenance Tab ------------------------------------------------------------------
export function DetailsPanel({
  image,
  prediction,
  k,
  subject,
  canAssignSubject,
  onSaveSubject,
}: {
  image: ImageDetail;
  prediction: Prediction | undefined;
  k: number;
  subject: string | null;
  canAssignSubject: boolean;
  onSaveSubject: (pseudonym: string, reason: string) => Promise<void>;
}) {
  const g = image.geometry;
  const m = prediction?.metadata.model;
  return (
    <div className="grid gap-5 lg:grid-cols-2">
      <PanelCard title="Image &amp; Geometry">
        <KeyValue
          items={[
            { label: "Image ID", value: image.image_id, mono: true },
            { label: "Case label", value: image.case_label },
            { label: "Volume shape", value: `${image.shape[0]} B-scans · ${image.shape[1]} × ${image.shape[2]} px` },
            { label: "Spacing (x, y, z)", value: `${g.spacing_xyz.map((s) => s.toPrecision(4)).join(", ")} mm` },
            { label: "Origin", value: g.origin_xyz.map((s) => s.toFixed(3)).join(", ") },
            { label: "Calibration", value: g.calibration_verified ? "Verified" : "Not verified (from file header)" },
            { label: "Pixel dtype", value: image.dtype },
            { label: "SHA-256 blob", value: shortHash(image.blob, 24), mono: true },
          ]}
        />
      </PanelCard>

      <PanelCard title="Patient Pseudonym &amp; Provenance">
        <SubjectEditor current={subject} canAssign={canAssignSubject} onSave={onSaveSubject} />
      </PanelCard>

      {prediction && m && (
        <PanelCard title="Model Provenance">
          <KeyValue
            items={[
              { label: "Version", value: prediction.model_version, mono: true },
              { label: "Architecture", value: `${m.architecture} (dropout ${m.dropout})` },
              { label: "Weights SHA-256", value: shortHash(prediction.weights_sha256, 24), mono: true },
              { label: "Trained on", value: m.trained_on_dataset },
              { label: "Split ID", value: m.split_id ?? "—" },
              { label: "Ontology", value: m.ontology_version },
              { label: "Checkpoint epoch", value: m.epoch },
            ]}
          />
          {m.trained_on_dataset.startsWith("none@") && (
            <Notice tone="warning" className="mt-3">
              Untrained test checkpoint. Output is synthetic/random and for software verification only.
            </Notice>
          )}
        </PanelCard>
      )}

      {prediction && (
        <PanelCard title="Prediction Run &amp; Limitations">
          <KeyValue
            items={[
              { label: "Prediction ID", value: prediction.prediction_id, mono: true },
              { label: "Created", value: `${formatDateTime(prediction.created_at)} by ${prediction.created_by}` },
              { label: "MC samples", value: prediction.n_samples },
              { label: "Seed", value: prediction.seed },
              { label: "Inference runtime", value: `${prediction.metadata.inference_seconds.toFixed(2)} s on ${prediction.metadata.device}` },
              { label: `Retina pixels (B-scan ${k + 1})`, value: prediction.metadata.per_bscan[k]?.retina_pixels.toLocaleString() ?? "—" },
            ]}
          />
          <ul className="mt-4 flex list-disc flex-col gap-1 border-t border-line pt-3 pl-4 text-xs text-muted">
            {prediction.metadata.disclaimers.map((d) => (
              <li key={d}>{d}</li>
            ))}
          </ul>
        </PanelCard>
      )}
    </div>
  );
}

// --- Expert Review & Approval Panel -------------------------------------------------------------
export function ReviewPanel({
  annotation,
  me,
  canReview,
  onAction,
  busy,
  onSelect,
  onOpenVersion,
}: {
  annotation: Annotation | undefined;
  me: string;
  canReview: boolean;
  onAction: (action: "submit" | "approve" | "reject", statement: string, acknowledge?: boolean) => Promise<void>;
  busy: boolean;
  onSelect: (k: number) => void;
  onOpenVersion: (aid: string) => void;
}) {
  const [acknowledged, setAcknowledged] = useState(false);
  const [dialog, setDialog] = useState<"approve" | "reject" | null>(null);
  const [statement, setStatement] = useState("");
  const [confirmed, setConfirmed] = useState(false);

  if (!annotation) {
    return (
      <PanelCard title="Annotation History &amp; Review">
        <p className="text-xs text-muted">Save a draft correction or select an existing annotation version in the top selector to submit or review it.</p>
      </PanelCard>
    );
  }
  const isAuthor = annotation.author === me;
  const close = () => {
    setDialog(null);
    setStatement("");
    setConfirmed(false);
  };

  return (
    <div className="flex flex-col gap-4">
      <PanelCard title={`Revision ${annotation.revision ?? "?"} Review`} aside={<StatusBadge status={annotation.status} />}>
        <div className="flex flex-col gap-3">
          <div className={`rounded-lg px-3 py-2 text-xs font-medium ${annotation.ground_truth ? "bg-ok-wash text-ok" : "bg-porcelain text-muted"}`}>
            {annotation.ground_truth ? "Active ground truth for this scan." : "Not active ground truth (most recent approved revision becomes ground truth)."}
          </div>
          <KeyValue
            items={[
              { label: "Author", value: annotation.author_name ?? annotation.author },
              { label: "Edited B-scans", value: annotation.summary.edited_bscans?.map((j) => j + 1).join(", ") || "—" },
              { label: "Changed pixels", value: annotation.summary.changed_pixels?.toLocaleString() ?? "—" },
            ]}
          />
          {annotation.note && <p className="rounded-lg bg-porcelain px-3 py-2 text-xs whitespace-pre-wrap text-ink-2">{annotation.note}</p>}

          {annotation.quality && (
            <div className="border-t border-line pt-3">
              <p className="mb-1.5 text-xs font-semibold text-ink">Automated QC</p>
              <QualityReport warnings={annotation.quality.warnings} blocking={annotation.quality.blocking} onSelect={onSelect} />
            </div>
          )}

          <div className="flex flex-col gap-2 border-t border-line pt-3">
            {annotation.status === "draft" &&
              (isAuthor ? (
                <>
                  {!!annotation.quality?.warnings.length && <AcknowledgeWarnings checked={acknowledged} onChange={setAcknowledged} />}
                  <Button
                    variant="primary"
                    size="sm"
                    busy={busy}
                    disabled={!!annotation.quality?.warnings.length && !acknowledged}
                    onClick={() => onAction("submit", "", acknowledged)}
                    className="w-full"
                  >
                    Submit for Expert Approval
                  </Button>
                </>
              ) : (
                <p className="text-xs text-muted">Only the author can submit this draft for review.</p>
              ))}

            {annotation.status === "submitted" &&
              (canReview && !isAuthor ? (
                <div className="flex gap-2">
                  <Button variant="primary" size="sm" onClick={() => setDialog("approve")} className="flex-1">
                    Approve
                  </Button>
                  <Button size="sm" variant="danger" onClick={() => setDialog("reject")} className="flex-1">
                    Request Changes
                  </Button>
                </div>
              ) : (
                <p className="text-xs text-muted">{isAuthor ? "Waiting for a second-person reviewer." : "Requires clinician review permission."}</p>
              ))}

            {(annotation.status === "approved" || annotation.status === "rejected") && (
              <p className="text-xs text-muted">Decision finalized. Save a new revision to propose further edits.</p>
            )}
          </div>
        </div>
      </PanelCard>

      <PanelCard title="Annotation History">
        <VersionHistory annotationId={annotation.annotation_id} onOpen={onOpenVersion} />
      </PanelCard>

      <Dialog
        open={dialog !== null}
        onClose={close}
        title={dialog === "approve" ? "Approve expert correction" : "Request changes"}
        description={`Revision by ${annotation.author_name ?? annotation.author}. Recorded immutably in the audit trail.`}
        footer={
          <>
            <Button onClick={close}>Cancel</Button>
            <Button
              variant={dialog === "approve" ? "primary" : "danger"}
              busy={busy}
              disabled={statement.trim().length < 10 || (dialog === "approve" && !confirmed)}
              onClick={async () => {
                await onAction(dialog!, statement.trim());
                close();
              }}
            >
              {dialog === "approve" ? "Approve" : "Request Changes"}
            </Button>
          </>
        }
      >
        <div className="flex flex-col gap-4">
          <Textarea
            data-autofocus
            aria-label="Review statement"
            placeholder={dialog === "approve" ? "Confirm which B-scans and layer boundaries were verified…" : "Specify which boundaries require revision…"}
            value={statement}
            onChange={(e) => setStatement(e.target.value)}
            maxLength={2000}
          />
          {dialog === "approve" && (
            <Checkbox
              checked={confirmed}
              onChange={(e) => setConfirmed(e.target.checked)}
              label="I reviewed the corrected boundaries across every edited B-scan."
              description="Approval is for research curation and is not a clinical sign-off."
            />
          )}
        </div>
      </Dialog>
    </div>
  );
}
