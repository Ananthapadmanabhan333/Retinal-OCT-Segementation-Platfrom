import { useQueryClient } from "@tanstack/react-query";
import {
  ChevronLeft,
  ChevronRight,
  Eye,
  FolderOpen,
  Maximize,
  Minus,
  Play,
  Plus,
  Save,
  Send,
  SlidersHorizontal,
  Upload,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, Navigate, useNavigate, useParams, useSearchParams } from "react-router";
import { useAuth } from "@/auth/AuthProvider";
import { Page } from "@/components/AppShell";
import {
  Breadcrumbs,
  Button,
  Dialog,
  EmptyState,
  ErrorState,
  Field,
  IconButton,
  Input,
  Loading,
  Notice,
  Select,
  Slider,
  Spinner,
  StatusBadge,
  Switch,
  Tabs,
  useToast,
} from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { formatDate } from "@/lib/format";
import {
  applyBoundaryPoints,
  bandsFrom,
  boundaryStroke,
  colormapCss,
  computePlaneMetrics,
  countDiff,
  labelsToPngBase64,
  paintStroke,
  renderLabels,
  renderUncertainty,
  smoothBoundary,
  type ColormapName,
} from "@/lib/labels";
import { keys, useAnnotations, useImage, useImages, usePrediction, useReviewRegions } from "@/lib/queries";
import { AnnotationSchema, PredictionSchema, type Annotation } from "@/lib/schemas";
import { labelsPath, useIntensity, usePlanes, usePrefetchNeighbours, type LabelSource, type Plane } from "@/workspace/data";
import { ComparePanel, RegionsPanel, type Region } from "@/workspace/hitlPanels";
import { AnnotatePanel, DetailsPanel, LayersPanel, ReviewPanel, UncertaintyPanel, type SourceOption } from "@/workspace/panels";
import { UncertaintySpine } from "@/workspace/UncertaintySpine";
import { fitView, Viewer, type Overlay, type Tool, type View } from "@/workspace/Viewer";

type WorkspaceTab = "segmentation" | "uncertainty" | "annotation" | "comparison" | "metadata";
const DEFAULT_MAPPING = { "0": "vitreous", "1": "ilm_opl", "2": "opl_isos", "3": "os", "4": "rpe", "5": "sub_rpe" };

/** Direct entry for sidebar "OCT Workspace": opens latest scan or shows a clean picker/upload state. */
export function WorkspaceIndexPage() {
  const { can } = useAuth();
  const images = useImages("", 0, 1);
  if (images.isPending) {
    return (
      <Page wide>
        <Loading label="Opening OCT Workspace" />
      </Page>
    );
  }
  const latest = images.data?.items[0];
  if (latest) {
    return <Navigate to={`/images/${latest.image_id}`} replace />;
  }
  return (
    <Page>
      <div className="py-12">
        <EmptyState
          title="No OCT scans available in workspace"
          icon={<Eye size={22} />}
          action={
            can("image:upload") ? (
              <Link to="/upload">
                <Button variant="primary" icon={<Upload size={15} />}>
                  Upload OCT Volume
                </Button>
              </Link>
            ) : undefined
          }
        >
          Upload an OCT volume (NRRD, NIfTI, MHA, TIFF, or PNG) to launch retinal layer segmentation, uncertainty maps, and expert annotation tools.
        </EmptyState>
      </div>
    </Page>
  );
}

function resolveTab(modeParam: string | undefined, tabParam: string | null): WorkspaceTab {
  if (modeParam === "uncertainty" || tabParam === "uncertainty" || tabParam === "regions") return "uncertainty";
  if (modeParam === "annotate" || tabParam === "annotate" || tabParam === "annotation" || tabParam === "review") return "annotation";
  if (modeParam === "compare" || modeParam === "comparison" || tabParam === "compare" || tabParam === "comparison") return "comparison";
  if (tabParam === "details" || tabParam === "metadata") return "metadata";
  return "segmentation";
}

export function WorkspacePage() {
  const { imageId = "", mode: modeParam } = useParams();
  const navigate = useNavigate();
  const { me, can } = useAuth();
  const { notify } = useToast();
  const qc = useQueryClient();
  const [params, setParams] = useSearchParams();
  const image = useImage(imageId);
  const annotations = useAnnotations(imageId);

  const [activeTab, setActiveTabState] = useState<WorkspaceTab>(() => resolveTab(modeParam, params.get("tab")));
  useEffect(() => {
    setActiveTabState(resolveTab(modeParam, params.get("tab")));
  }, [modeParam, params]);

  const setActiveTab = (nextTab: WorkspaceTab) => {
    setActiveTabState(nextTab);
    const nextParams = new URLSearchParams(params);
    nextParams.set("tab", nextTab);
    const modeSlug = nextTab === "segmentation" ? "" : nextTab === "annotation" ? "/annotate" : nextTab === "uncertainty" ? "/uncertainty" : "";
    navigate(`/images/${imageId}${modeSlug}?${nextParams.toString()}`, { replace: true });
  };

  // --- Source selection (Model prediction vs Expert annotation) ---
  const predictions = image.data?.predictions ?? [];
  const annotationId = params.get("annotation");
  const predictionParam = params.get("prediction");
  const selectedAnnotation: Annotation | undefined = annotations.data?.find((a) => a.annotation_id === annotationId);
  const source: LabelSource | null = annotationId
    ? { kind: "annotation", id: annotationId }
    : predictionParam || predictions[0]
      ? { kind: "prediction", id: predictionParam ?? predictions[0]!.prediction_id }
      : null;

  const uncPredictionId = useMemo(() => {
    if (source?.kind === "prediction") return source.id;
    let a = selectedAnnotation;
    const byId = new Map(annotations.data?.map((x) => [x.annotation_id, x]));
    for (let guard = 0; a && guard < 50; guard++) {
      if (a.parent_prediction_id) return a.parent_prediction_id;
      a = a.parent_annotation_id ? byId.get(a.parent_annotation_id) : undefined;
    }
    return predictions[0]?.prediction_id ?? null;
  }, [source, selectedAnnotation, annotations.data, predictions]);

  const prediction = usePrediction(uncPredictionId);
  const bands = useMemo(() => bandsFrom(prediction.data?.metadata.model.label_mapping ?? DEFAULT_MAPPING), [prediction.data]);

  const n = image.data?.shape[0] ?? 0;
  const rows = image.data?.shape[1] ?? 0;
  const cols = image.data?.shape[2] ?? 0;
  const [k, setKState] = useState(0);
  const initialisedFor = useRef<string | null>(null);
  useEffect(() => {
    if (n && initialisedFor.current !== imageId) {
      initialisedFor.current = imageId;
      setKState(Math.floor(n / 2));
    }
  }, [n, imageId]);
  const setK = useCallback((value: number) => setKState(Math.max(0, Math.min(n - 1, value))), [n]);

  // --- Display & viewer controls ---
  const prefs = me?.preferences ?? {};
  const [visible, setVisible] = useState<Record<number, boolean>>({});
  useEffect(() => setVisible(Object.fromEntries(bands.map((b) => [b.band, b.defaultVisible]))), [bands]);
  const [fill, setFill] = useState(true);
  const [outline, setOutline] = useState(prefs.show_outline !== false);
  const [opacity, setOpacity] = useState(typeof prefs.overlay_opacity === "number" ? prefs.overlay_opacity : 0.38);
  const [showUnc, setShowUnc] = useState(false);
  const [showDiffToggle, setShowDiffToggle] = useState(false);
  const [kind, setKind] = useState<"entropy" | "mutual_information">("entropy");
  const [uncViewMode, setUncViewMode] = useState<"overlay" | "entropy" | "mutual_information" | "variance_na">("overlay");
  const [colormap, setColormap] = useState<ColormapName>(prefs.colormap === "viridis" ? "viridis" : "magma");
  const [uncOpacity, setUncOpacity] = useState(typeof prefs.uncertainty_opacity === "number" ? prefs.uncertainty_opacity : 0.65);
  const [threshold, setThreshold] = useState(0.15);
  const [contrast, setContrast] = useState(1);
  const [brightness, setBrightness] = useState(1);
  const [contrastOpen, setContrastOpen] = useState(false);
  const [eyeLabel, setEyeLabel] = useState<"OD" | "OS" | "Unknown">(() => {
    const lbl = (image.data?.case_label ?? "").toUpperCase();
    return lbl.includes("OS") ? "OS" : lbl.includes("OD") ? "OD" : "Unknown";
  });
  useEffect(() => {
    const lbl = (image.data?.case_label ?? "").toUpperCase();
    if (lbl.includes("OS")) setEyeLabel("OS");
    else if (lbl.includes("OD")) setEyeLabel("OD");
  }, [image.data?.case_label]);

  const [boundary, setBoundary] = useState(1);
  const [regionsTop, setRegionsTop] = useState(10);
  const [selectedRegion, setSelectedRegion] = useState<Region | null>(null);
  const [view, setView] = useState<View | null>(null);
  const [tool, setTool] = useState<Tool>("probe");
  const [radius, setRadius] = useState(4);
  const [activeBand, setActiveBand] = useState(1);
  const [hover, setHover] = useState<[number, number] | null>(null);
  const [controlPoints, setControlPoints] = useState<[number, number][]>([]);

  useEffect(() => {
    if (activeTab === "annotation") {
      setTool((t) => (t === "probe" ? "boundary" : t));
    } else if (activeTab === "segmentation" || activeTab === "uncertainty" || activeTab === "comparison") {
      setTool((t) => (t === "pan" ? "pan" : "probe"));
    }
  }, [activeTab]);

  // --- B-scan planes & prefetch ---
  const intensity = useIntensity(imageId, k);
  const planes = usePlanes(source, uncPredictionId, k, kind);
  const needParentLabels = (activeTab === "comparison" || showDiffToggle) && !!uncPredictionId;
  const parentSource: LabelSource | null = needParentLabels && uncPredictionId ? { kind: "prediction", id: uncPredictionId } : null;
  const comparePlanes = usePlanes(parentSource, null, k, kind);
  const regions = useReviewRegions(activeTab === "uncertainty" || selectedRegion ? uncPredictionId : null, kind, regionsTop);
  usePrefetchNeighbours(imageId, source, uncPredictionId, k, n, kind);

  // --- Editing state & undo/redo ---
  const edits = useRef(new Map<number, Uint8Array>());
  const bases = useRef(new Map<number, Uint8Array>());
  const undoStack = useRef(new Map<number, Uint8Array[]>());
  const redoStack = useRef(new Map<number, Uint8Array[]>());
  const strokeOpen = useRef(false);
  const [version, setVersion] = useState(0);
  const bump = () => setVersion((v) => v + 1);
  const dirty = [...edits.current.entries()]
    .filter(([j, arr]) => bases.current.has(j) && countDiff(arr, bases.current.get(j)!) > 0)
    .map(([j]) => j)
    .sort((a, b) => a - b);

  const sourceKey = source ? `${source.kind}:${source.id}` : "";
  useEffect(() => {
    edits.current.clear();
    bases.current.clear();
    undoStack.current.clear();
    redoStack.current.clear();
    setControlPoints([]);
    bump();
  }, [sourceKey]);
  useEffect(() => {
    setControlPoints([]);
  }, [k]);
  useEffect(() => {
    if (!dirty.length) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty.length]);

  const basePlane: Plane | undefined = planes.labels.data;
  const current: Uint8Array | undefined = edits.current.get(k) ?? basePlane?.values;
  const canAnnotate = can("annotation:create") && !!source;

  const ensureWorkingCopy = useCallback(() => {
    if (!basePlane) return null;
    if (!edits.current.has(k)) {
      bases.current.set(k, basePlane.values.slice());
      edits.current.set(k, basePlane.values.slice());
    }
    return edits.current.get(k)!;
  }, [basePlane, k]);

  const pushUndoSnapshot = useCallback(
    (arr: Uint8Array) => {
      const stack = undoStack.current.get(k) ?? [];
      stack.push(arr.slice());
      if (stack.length > 50) stack.shift();
      undoStack.current.set(k, stack);
      redoStack.current.set(k, []);
    },
    [k],
  );

  const onStroke = useCallback(
    (from: [number, number], to: [number, number]) => {
      if (!basePlane || !canAnnotate || (tool !== "brush" && tool !== "erase" && tool !== "boundary")) return;
      const arr = ensureWorkingCopy();
      if (!arr) return;
      if (!strokeOpen.current) {
        strokeOpen.current = true;
        pushUndoSnapshot(arr);
      }
      const changed =
        tool === "boundary"
          ? boundaryStroke(arr, basePlane.width, basePlane.height, from, to, boundary)
          : paintStroke(arr, basePlane.width, basePlane.height, from, to, radius, tool === "erase" ? 0 : activeBand + 1);
      if (changed) bump();
    },
    [basePlane, canAnnotate, tool, ensureWorkingCopy, pushUndoSnapshot, boundary, radius, activeBand],
  );

  const onStrokeEnd = useCallback(() => {
    strokeOpen.current = false;
    bump();
  }, []);

  const onPointClick = useCallback(
    (pt: [number, number]) => {
      if (!canAnnotate) return;
      if (tool === "add_point") {
        setControlPoints((pts) => [...pts, [Math.round(pt[0]), Math.round(pt[1])]]);
      } else if (tool === "delete_point") {
        setControlPoints((pts) => {
          if (!pts.length) return pts;
          let bestIdx = -1;
          let bestDist = Infinity;
          pts.forEach((p, idx) => {
            const d = Math.hypot(p[0] - pt[0], p[1] - pt[1]);
            if (d < bestDist) {
              bestDist = d;
              bestIdx = idx;
            }
          });
          if (bestIdx >= 0 && bestDist < 24) {
            return pts.filter((_, i) => i !== bestIdx);
          }
          return pts;
        });
      }
    },
    [canAnnotate, tool],
  );

  const applyControlCurve = useCallback(() => {
    if (!basePlane || !canAnnotate || !controlPoints.length) return;
    const arr = ensureWorkingCopy();
    if (!arr) return;
    pushUndoSnapshot(arr);
    const changed = applyBoundaryPoints(arr, basePlane.width, basePlane.height, controlPoints, boundary);
    setControlPoints([]);
    bump();
    notify(changed > 0 ? `Applied boundary curve (${changed} px updated).` : "Boundary unchanged along selected points.");
  }, [basePlane, canAnnotate, controlPoints, ensureWorkingCopy, pushUndoSnapshot, boundary, notify]);

  const handleSmoothBoundary = useCallback(() => {
    if (!basePlane || !canAnnotate) return;
    const arr = ensureWorkingCopy();
    if (!arr) return;
    pushUndoSnapshot(arr);
    const changed = smoothBoundary(arr, basePlane.width, basePlane.height, boundary, 7);
    bump();
    notify(changed > 0 ? `Smoothed boundary (${changed} px adjusted).` : "Boundary is already smooth.");
  }, [basePlane, canAnnotate, ensureWorkingCopy, pushUndoSnapshot, boundary, notify]);

  const undo = useCallback(() => {
    const stack = undoStack.current.get(k);
    const arr = edits.current.get(k);
    if (!stack?.length || !arr) return;
    (redoStack.current.get(k) ?? redoStack.current.set(k, []).get(k)!).push(arr.slice());
    edits.current.set(k, stack.pop()!);
    bump();
  }, [k]);

  const redo = useCallback(() => {
    const stack = redoStack.current.get(k);
    const arr = edits.current.get(k);
    if (!stack?.length || !arr) return;
    undoStack.current.get(k)?.push(arr.slice());
    edits.current.set(k, stack.pop()!);
    bump();
  }, [k]);

  const revert = () => {
    edits.current.delete(k);
    undoStack.current.delete(k);
    redoStack.current.delete(k);
    setControlPoints([]);
    bump();
  };

  // --- Computed Overlays ---
  const labelsImage = useMemo(() => {
    if (!current || !basePlane) return null;
    return renderLabels(current, basePlane.width, basePlane.height, bands, visible, {
      fill: fill && activeTab !== "uncertainty",
      outline,
      opacity,
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [current, basePlane, bands, visible, fill, outline, opacity, version, activeTab]);

  const uncImage = useMemo(() => {
    const u = planes.uncertainty.data;
    const active = activeTab === "uncertainty" ? uncViewMode !== "variance_na" : showUnc;
    if (!u || !active) return null;
    return renderUncertainty(u.values, u.width, u.height, colormap, activeTab === "uncertainty" ? uncOpacity : uncOpacity, threshold);
  }, [planes.uncertainty.data, showUnc, activeTab, uncViewMode, colormap, uncOpacity, threshold]);

  const originalLabelsImage = useMemo(() => {
    const parent = comparePlanes.labels.data;
    if (!parent) return null;
    return renderLabels(parent.values, parent.width, parent.height, bands, visible, { fill, outline, opacity });
  }, [comparePlanes.labels.data, bands, visible, fill, outline, opacity]);

  const diffXorImage = useMemo(() => {
    const parent = comparePlanes.labels.data;
    if (!parent || !current || parent.values.length !== current.length) return null;
    const imgData = new ImageData(parent.width, parent.height);
    for (let i = 0; i < current.length; i++) {
      if (current[i] !== parent.values[i]) {
        // Electric violet-magenta highlight matching Screen 6 XOR map
        imgData.data[i * 4] = 192;
        imgData.data[i * 4 + 1] = 104;
        imgData.data[i * 4 + 2] = 255;
        imgData.data[i * 4 + 3] = 235;
      }
    }
    return imgData;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [comparePlanes.labels.data, current, version]);

  const planeAgreement = useMemo(() => {
    const parent = comparePlanes.labels.data;
    if (!parent || !current || parent.values.length !== current.length) return null;
    return computePlaneMetrics(parent.values, current, bands);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [comparePlanes.labels.data, current, bands, version]);

  const highUncPercent = useMemo(() => {
    const u = planes.uncertainty.data;
    if (!u || !u.values.length) return null;
    const cut = Math.round(threshold * 255);
    let above = 0;
    for (let i = 0; i < u.values.length; i++) if (u.values[i]! >= cut) above++;
    return (above / u.values.length) * 100;
  }, [planes.uncertainty.data, threshold]);

  const overlays: Overlay[] = useMemo(() => {
    const out: Overlay[] = [];
    if (activeTab === "uncertainty" && regions.data) {
      for (const f of regions.data.anatomical_findings) if (f.bscan === k) out.push({ x0: f.x0, x1: f.x1, colour: "rgba(229,72,77,0.88)" });
      for (const u of regions.data.uncertainty_ranking) if (u.bscan === k) out.push({ x0: u.x0, x1: u.x1, y0: u.y0, y1: u.y1, colour: "rgba(243,165,59,0.9)" });
    }
    if (selectedRegion && selectedRegion.bscan === k) {
      out.push({ x0: selectedRegion.x0, x1: selectedRegion.x1, y0: selectedRegion.y0, y1: selectedRegion.y1, colour: selectedRegion.colour, selected: true });
    }
    return out;
  }, [activeTab, regions.data, selectedRegion, k]);

  const viewerBox = useRef<HTMLDivElement>(null);
  const selectRegion = (r: Region) => {
    setSelectedRegion(r);
    setK(r.bscan);
    const box = viewerBox.current?.getBoundingClientRect();
    if (!box) return;
    const y0 = r.y0 ?? 0;
    const y1 = r.y1 ?? rows;
    const pad = 24;
    const fitted = fitView(box.width, box.height, r.x1 - r.x0 + pad * 2, y1 - y0 + pad * 2);
    const scale = Math.min(fitted.scale, 12);
    setView({ scale, tx: box.width / 2 - ((r.x0 + r.x1) / 2) * scale, ty: box.height / 2 - ((y0 + y1) / 2) * scale });
  };

  const zoomBy = (f: number) => {
    const box = viewerBox.current?.getBoundingClientRect();
    if (!box || !cols) return;
    setView((v) => {
      const base = v ?? { scale: Math.min(box.width / cols, box.height / rows) * 0.96, tx: 0, ty: 0 };
      const cx = box.width / 2;
      const cy = box.height / 2;
      const scale = Math.min(40, Math.max(0.1, base.scale * f));
      const r = scale / base.scale;
      return v ? { scale, tx: cx - (cx - base.tx) * r, ty: cy - (cy - base.ty) * r } : { scale, tx: cx - (cols * scale) / 2, ty: cy - (rows * scale) / 2 };
    });
  };

  // --- Keyboard shortcuts ---
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      if (t.closest("input, textarea, select, [role=dialog], [role=slider], [role=tab]")) return;
      const mod = e.ctrlKey || e.metaKey;
      if (mod && e.key.toLowerCase() === "z") {
        e.preventDefault();
        if (e.shiftKey) redo();
        else undo();
        return;
      }
      if (mod && e.key.toLowerCase() === "y") {
        e.preventDefault();
        redo();
        return;
      }
      if (mod || e.altKey) return;
      const actions: Record<string, () => void> = {
        ArrowRight: () => setK(k + 1),
        ArrowLeft: () => setK(k - 1),
        "0": () => setView(null),
        "+": () => zoomBy(1.25),
        "=": () => zoomBy(1.25),
        "-": () => zoomBy(0.8),
        b: () => setTool("brush"),
        e: () => setTool("erase"),
        h: () => setTool("pan"),
        m: () => setTool("boundary"),
        p: () => setTool("add_point"),
        d: () => setTool("delete_point"),
        i: () => setTool("probe"),
        u: () => setShowUnc((s) => !s),
        "[": () => setRadius((r) => Math.max(1, r - 1)),
        "]": () => setRadius((r) => Math.min(30, r + 1)),
      };
      const fn = actions[e.key];
      if (fn) {
        e.preventDefault();
        fn();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  // --- Save & Review Actions ---
  const [saving, setSaving] = useState(false);
  const [note, setNote] = useState("");
  const [reviewBusy, setReviewBusy] = useState(false);
  const [runOpen, setRunOpen] = useState(false);
  const [blocked, setBlocked] = useState<string | null>(null);

  const changeSource = (value: string) => {
    if (dirty.length) {
      setBlocked(value);
      return;
    }
    applySource(value);
  };
  const applySource = (value: string) => {
    const [kindOf, id] = value.split(":");
    const next = new URLSearchParams(params);
    next.delete("annotation");
    next.delete("prediction");
    next.set(kindOf === "annotation" ? "annotation" : "prediction", id!);
    setParams(next, { replace: true });
  };

  const save = async () => {
    if (!source || !dirty.length) return;
    setSaving(true);
    try {
      const payload = await Promise.all(dirty.map(async (j) => ({ bscan: j, png_base64: await labelsToPngBase64(edits.current.get(j)!, cols, rows) })));
      const body = {
        [source.kind === "prediction" ? "parent_prediction_id" : "parent_annotation_id"]: source.id,
        note: note.trim(),
        edits: payload,
      };
      const created = await api.post(`/images/${imageId}/annotations/edits`, body, { schema: AnnotationSchema });
      for (const j of dirty) {
        qc.setQueryData(["plane", labelsPath({ kind: "annotation", id: created.annotation_id }, j)], {
          values: edits.current.get(j)!.slice(),
          width: cols,
          height: rows,
        });
      }
      edits.current.clear();
      bases.current.clear();
      setNote("");
      await qc.invalidateQueries({ queryKey: keys.annotations(imageId) });
      await qc.invalidateQueries({ queryKey: keys.image(imageId) });
      void qc.invalidateQueries({ queryKey: keys.dashboard });
      const next = new URLSearchParams(params);
      next.delete("prediction");
      next.set("annotation", created.annotation_id);
      next.set("tab", "annotation");
      setParams(next);
      notify(`Draft saved (${dirty.length} edited B-scan${dirty.length === 1 ? "" : "s"}). Ready to submit for expert approval.`);
    } catch (err) {
      notify(err instanceof ApiError ? err.userMessage : "Saving failed.", "danger");
    } finally {
      setSaving(false);
    }
  };

  const reviewAction = async (action: "submit" | "approve" | "reject", statement: string, acknowledge = false) => {
    if (!selectedAnnotation) return;
    setReviewBusy(true);
    try {
      await api.post(
        `/annotations/${selectedAnnotation.annotation_id}/${action}`,
        { statement, acknowledge_warnings: acknowledge },
        { schema: AnnotationSchema },
      );
      await qc.invalidateQueries({ queryKey: keys.annotations(imageId) });
      void qc.invalidateQueries({ queryKey: ["history"] });
      void qc.invalidateQueries({ queryKey: ["learning-queue"] });
      void qc.invalidateQueries({ queryKey: ["reviews"] });
      void qc.invalidateQueries({ queryKey: keys.dashboard });
      notify({ submit: "Submitted for expert review.", approve: "Expert correction approved.", reject: "Changes requested." }[action]);
    } catch (err) {
      notify(err instanceof ApiError ? err.userMessage : "Review action failed.", "danger");
    } finally {
      setReviewBusy(false);
    }
  };

  if (image.isPending) {
    return (
      <Page wide>
        <Loading label="Opening OCT volume" />
      </Page>
    );
  }
  if (image.error) {
    return (
      <Page wide>
        <ErrorState error={image.error} onRetry={() => image.refetch()} />
      </Page>
    );
  }

  const img = image.data!;
  const sources: SourceOption[] = [
    ...predictions.map((p, i) => ({
      value: `prediction:${p.prediction_id}`,
      label: `${p.model_version}${i === 0 ? " (Latest)" : ""} · ${formatDate(p.created_at)}`,
    })),
    ...(annotations.data ?? [])
      .slice()
      .reverse()
      .map((a) => ({
        value: `annotation:${a.annotation_id}`,
        label: `Rev ${a.revision ?? "?"} (${a.status}) · ${a.author}`,
      })),
  ];

  const perBscan = prediction.data?.metadata.per_bscan ?? [];
  const spineValues = Array.from({ length: n }, (_, j) => perBscan[j]?.retina_mean_entropy ?? null);
  const spineMax = Math.max(0.05, ...spineValues.filter((v): v is number => v != null));
  const hoverLabel = hover && current ? current[hover[1] * cols + hover[0]] : undefined;
  const hoverUnc = hover && planes.uncertainty.data ? planes.uncertainty.data.values[hover[1] * cols + hover[0]]! / 255 : null;
  const sp = img.geometry.spacing_xyz;
  const scaleBarPx = img.geometry.calibration_verified && sp[0] ? 0.5 / sp[0] : 100;
  const scaleBarLabel = img.geometry.calibration_verified && sp[0] ? "500 µm" : "100 px";

  const viewerStatus =
    intensity.error || planes.labels.error ? (
      <span className="pointer-events-auto rounded-xl bg-navy/90 px-4 py-2 text-xs text-white shadow">
        B-scan could not be loaded.{" "}
        <button
          className="cursor-pointer font-semibold text-accent underline"
          onClick={() => {
            void intensity.refetch();
            void planes.labels.refetch();
          }}
        >
          Retry
        </button>
      </span>
    ) : intensity.isPending ? (
      <Spinner className="text-accent" size={24} />
    ) : null;

  const noSegmentation = !source;
  const viewerLabel = `B-scan ${k + 1} of ${n}, case ${img.case_label}`;
  const headerStatus = selectedAnnotation ? selectedAnnotation.status : prediction.data ? "active" : "draft";
  const headerStatusLabel = selectedAnnotation
    ? undefined
    : prediction.data
      ? "Segmented"
      : "Unsegmented";
  const canQuickSubmit =
    !!selectedAnnotation &&
    selectedAnnotation.status === "draft" &&
    selectedAnnotation.author === me?.user.username &&
    !(selectedAnnotation.quality?.warnings.length ?? 0);

  return (
    <Page wide>
      {/* Top Breadcrumb & Case Header matching Screens 3–6 */}
      <div className="mb-4 flex flex-col gap-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <Breadcrumbs items={[{ label: "OCT Workspace", to: "/images" }, { label: img.case_label }]} />
          <Link to="/images" className="inline-flex items-center gap-1.5 text-xs font-semibold text-violet hover:underline">
            <FolderOpen size={14} /> Switch OCT Scan
          </Link>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2.5">
              <h1 className="truncate text-2xl font-bold tracking-tight text-ink">{img.case_label}</h1>
              <StatusBadge status={headerStatus} label={headerStatusLabel} />
              {dirty.length > 0 && (
                <span className="rounded-full bg-amber-wash px-2.5 py-0.5 text-xs font-semibold text-amber">
                  {dirty.length} unsaved B-scan{dirty.length === 1 ? "" : "s"}
                </span>
              )}
            </div>
            <div className="mt-1.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted">
              <span>
                Patient: <strong className="font-mono text-ink-2">{img.subject_pseudonym ?? "Unassigned"}</strong>
              </span>
              <span>
                Scan Date: <strong className="text-ink-2">{formatDate(img.created_at)}</strong>
              </span>
              <span className="inline-flex items-center gap-1.5">
                Eye:
                <select
                  aria-label="Eye selection"
                  value={eyeLabel}
                  onChange={(e) => setEyeLabel(e.target.value as "OD" | "OS" | "Unknown")}
                  className="cursor-pointer rounded border border-line bg-surface px-1.5 py-0.5 text-xs font-semibold text-ink"
                >
                  <option value="OD">OD (Right)</option>
                  <option value="OS">OS (Left)</option>
                  <option value="Unknown">Unspecified</option>
                </select>
              </span>
              <span className="tabular">
                B-scan: <strong className="text-ink-2">{k + 1} / {n}</strong> ({rows} × {cols} px)
              </span>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {sources.length > 0 && (
              <Select
                aria-label="Model or annotation version"
                value={sourceKey}
                onChange={(e) => changeSource(e.target.value)}
                className="w-56"
              >
                {sources.map((s) => (
                  <option key={s.value} value={s.value}>
                    {s.label}
                  </option>
                ))}
              </Select>
            )}
            {can("prediction:create") && (
              <Button variant="soft" size="md" icon={<Play size={14} />} onClick={() => setRunOpen(true)}>
                Run AI
              </Button>
            )}
            {canAnnotate && (
              <Button variant="secondary" size="md" icon={<Save size={14} />} onClick={save} busy={saving} disabled={!dirty.length}>
                Save
              </Button>
            )}
            <Button
              variant="primary"
              size="md"
              icon={<Send size={14} />}
              busy={reviewBusy}
              disabled={!canQuickSubmit}
              title={
                canQuickSubmit
                  ? "Submit this draft revision for second-person expert review"
                  : "Save a draft correction (with no unacknowledged QC warnings) to submit for approval"
              }
              onClick={() => reviewAction("submit", "", false)}
            >
              Submit for Approval
            </Button>
          </div>
        </div>

        {/* 5 Workspace Sub-Navigation Tabs matching Screens 3, 4, 5, 6 */}
        <Tabs
          label="OCT Workspace mode"
          value={activeTab}
          onChange={setActiveTab}
          tabs={[
            { id: "segmentation", label: "Segmentation" },
            { id: "uncertainty", label: "Uncertainty" },
            { id: "annotation", label: "Annotation" },
            { id: "comparison", label: "Comparison" },
            { id: "metadata", label: "Metadata" },
          ]}
        />
      </div>

      {/* TAB 5: METADATA */}
      {activeTab === "metadata" ? (
        <DetailsPanel
          image={img}
          prediction={prediction.data}
          k={k}
          subject={img.subject_pseudonym ?? null}
          canAssignSubject={can("subject:assign")}
          onSaveSubject={async (pseudonym, reason) => {
            await api.put(`/images/${imageId}/subject`, { pseudonym, reason });
            await qc.invalidateQueries({ queryKey: keys.image(imageId) });
            await qc.invalidateQueries({ queryKey: keys.annotations(imageId) });
            notify("Patient pseudonym saved.");
          }}
        />
      ) : (
        /* SCREENS 3, 4, 5, 6 MAIN 2-COLUMN WORKSPACE */
        <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1fr)_350px]">
          {/* Left Centerpiece: OCT Viewer Card */}
          <div className="flex min-w-0 flex-col gap-3.5">
            {noSegmentation && (
              <Notice
                tone="info"
                title="Volume has not been segmented yet"
                action={
                  can("prediction:create") && (
                    <Button variant="primary" size="sm" icon={<Play size={13} />} onClick={() => setRunOpen(true)}>
                      Run Segmentation
                    </Button>
                  )
                }
              >
                Run AI segmentation using the active champion model to generate retinal layer boundaries and Monte Carlo uncertainty maps.
              </Notice>
            )}

            {/* SCREEN 6: COMPARISON LAYOUT (Side-by-Side + Difference XOR) */}
            {activeTab === "comparison" ? (
              <div className="flex flex-col gap-4">
                <div className="dicnn-card flex flex-wrap items-center justify-between gap-2 px-4 py-2.5">
                  <div className="flex items-center gap-1.5">
                    <IconButton label="Previous B-scan" onClick={() => setK(k - 1)} disabled={k <= 0}>
                      <ChevronLeft size={16} />
                    </IconButton>
                    <span className="tabular text-xs font-semibold text-ink">
                      B-scan {k + 1} / {n}
                    </span>
                    <IconButton label="Next B-scan" onClick={() => setK(k + 1)} disabled={k >= n - 1}>
                      <ChevronRight size={16} />
                    </IconButton>
                  </div>
                  <div className="flex items-center gap-1">
                    <IconButton label="Zoom out" onClick={() => zoomBy(0.8)}>
                      <Minus size={15} />
                    </IconButton>
                    <IconButton label="Zoom in" onClick={() => zoomBy(1.25)}>
                      <Plus size={15} />
                    </IconButton>
                    <IconButton label="Fit synchronized views" onClick={() => setView(null)}>
                      <Maximize size={14} />
                    </IconButton>
                    <span className="tabular ml-1 text-xs font-medium text-muted">{view ? `${Math.round(view.scale * 100)}%` : "Fit"}</span>
                  </div>
                </div>

                <div ref={viewerBox} className="grid gap-4 md:grid-cols-2">
                  <div className="dicnn-card overflow-hidden">
                    <div className="flex items-center justify-between border-b border-line px-4 py-2.5">
                      <span className="text-xs font-semibold text-ink">
                        AI Prediction ({prediction.data?.model_version ?? "Original"})
                      </span>
                      <StatusBadge status="registered" label="Before" />
                    </div>
                    <div className="h-[290px]">
                      <Viewer
                        width={cols}
                        height={rows}
                        intensity={intensity.data}
                        labels={originalLabelsImage}
                        uncertainty={null}
                        view={view}
                        onViewChange={setView}
                        tool="pan"
                        brushRadius={radius}
                        contrast={contrast}
                        brightness={brightness}
                        onHover={setHover}
                        label={`${viewerLabel} AI prediction`}
                        status={viewerStatus}
                        scaleBarLabel={scaleBarLabel}
                        scaleBarPx={scaleBarPx}
                      />
                    </div>
                  </div>

                  <div className="dicnn-card overflow-hidden">
                    <div className="flex items-center justify-between border-b border-line px-4 py-2.5">
                      <span className="text-xs font-semibold text-ink">
                        Expert Corrected {selectedAnnotation ? `(Rev ${selectedAnnotation.revision ?? "?"})` : "(Select annotation)"}
                      </span>
                      <StatusBadge status={selectedAnnotation ? "approved" : "draft"} label="After" />
                    </div>
                    <div className="h-[290px]">
                      <Viewer
                        width={cols}
                        height={rows}
                        intensity={intensity.data}
                        labels={labelsImage}
                        uncertainty={null}
                        view={view}
                        onViewChange={setView}
                        tool="pan"
                        brushRadius={radius}
                        contrast={contrast}
                        brightness={brightness}
                        onHover={setHover}
                        label={`${viewerLabel} Expert corrected`}
                        status={viewerStatus}
                        scaleBarLabel={scaleBarLabel}
                        scaleBarPx={scaleBarPx}
                      />
                    </div>
                  </div>
                </div>

                {/* Bottom Full-Width Difference (XOR) Viewer */}
                <div className="dicnn-card overflow-hidden">
                  <div className="flex items-center justify-between border-b border-line px-4 py-2.5">
                    <span className="text-xs font-semibold text-ink">Difference (XOR)</span>
                    <span className="tabular text-xs text-muted">
                      {planeAgreement ? `${planeAgreement.changedPixels.toLocaleString()} changed pixels on B-scan ${k + 1}` : "Select an expert annotation to highlight pixel differences"}
                    </span>
                  </div>
                  <div className="h-[220px]">
                    <Viewer
                      width={cols}
                      height={rows}
                      intensity={intensity.data}
                      labels={diffXorImage}
                      uncertainty={null}
                      view={view}
                      onViewChange={setView}
                      tool="pan"
                      brushRadius={radius}
                      contrast={0.85}
                      brightness={0.65}
                      onHover={setHover}
                      label={`${viewerLabel} Difference XOR`}
                      status={viewerStatus}
                    />
                  </div>
                </div>
              </div>
            ) : (
              /* SCREENS 3, 4, 5 SINGLE MAIN OCT VIEWER */
              <div className="dicnn-card overflow-hidden p-3">
                <div className="flex gap-3">
                  <div className="relative flex min-w-0 flex-1 flex-col overflow-hidden rounded-xl border border-viewer-line bg-viewer">
                    {/* Floating Dark Viewer Toolbar */}
                    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-viewer-line bg-viewer-2/95 px-3 py-2 text-viewer-text">
                      <div className="flex items-center gap-1">
                        <IconButton label="Previous B-scan" variant="viewer" onClick={() => setK(k - 1)} disabled={k <= 0}>
                          <ChevronLeft size={16} />
                        </IconButton>
                        <span className="tabular px-1.5 text-xs font-semibold text-white">
                          B-scan {k + 1} / {n}
                        </span>
                        <IconButton label="Next B-scan" variant="viewer" onClick={() => setK(k + 1)} disabled={k >= n - 1}>
                          <ChevronRight size={16} />
                        </IconButton>
                      </div>

                      <div className="relative flex items-center gap-1">
                        <IconButton label="Zoom out (-)" variant="viewer" onClick={() => zoomBy(0.8)}>
                          <Minus size={15} />
                        </IconButton>
                        <IconButton label="Zoom in (+)" variant="viewer" onClick={() => zoomBy(1.25)}>
                          <Plus size={15} />
                        </IconButton>
                        <IconButton label="Fit to view (0)" variant="viewer" onClick={() => setView(null)}>
                          <Maximize size={14} />
                        </IconButton>
                        <span className="tabular ml-1 w-11 text-center text-[11px] text-viewer-muted">
                          {view ? `${Math.round(view.scale * 100)}%` : "Fit"}
                        </span>
                        <IconButton
                          label="Contrast & Brightness"
                          variant="viewer"
                          aria-pressed={contrastOpen}
                          onClick={() => setContrastOpen((o) => !o)}
                        >
                          <SlidersHorizontal size={15} />
                        </IconButton>

                        {contrastOpen && (
                          <div className="absolute top-10 right-0 z-30 w-60 rounded-xl border border-viewer-line bg-viewer-2 p-3.5 text-viewer-text shadow-pop">
                            <div className="mb-2 flex items-center justify-between">
                              <span className="text-xs font-semibold text-white">Image Contrast</span>
                              <button
                                type="button"
                                onClick={() => {
                                  setContrast(1);
                                  setBrightness(1);
                                }}
                                className="cursor-pointer text-[11px] text-accent hover:underline"
                              >
                                Reset
                              </button>
                            </div>
                            <div className="flex flex-col gap-3">
                              <Slider dark label="Contrast" value={contrast} min={0.5} max={2.0} step={0.05} onChange={setContrast} format={(v) => `${Math.round(v * 100)}%`} />
                              <Slider dark label="Brightness" value={brightness} min={0.5} max={1.8} step={0.05} onChange={setBrightness} format={(v) => `${Math.round(v * 100)}%`} />
                            </div>
                          </div>
                        )}
                      </div>
                    </div>

                    {/* Canvas Viewport */}
                    <div ref={viewerBox} className="relative h-[430px] sm:h-[480px]">
                      {activeTab === "uncertainty" && uncViewMode === "variance_na" ? (
                        <div className="flex h-full flex-col items-center justify-center p-6 text-center text-viewer-text">
                          <p className="text-sm font-semibold text-white">Predictive Variance Map Unavailable</p>
                          <p className="mt-1.5 max-w-md text-xs text-viewer-muted">
                            The FastAPI inference engine currently exports <strong className="text-white">Predictive Entropy</strong> and{" "}
                            <strong className="text-white">Mutual Information</strong> from Monte Carlo Dropout passes. Predictive variance is not fabricated client-side.
                          </p>
                          <Button
                            size="sm"
                            variant="primary"
                            className="mt-4"
                            onClick={() => {
                              setUncViewMode("entropy");
                              setKind("entropy");
                            }}
                          >
                            Switch to Predictive Entropy
                          </Button>
                        </div>
                      ) : (
                        <Viewer
                          width={cols}
                          height={rows}
                          intensity={intensity.data}
                          labels={showDiffToggle && diffXorImage ? diffXorImage : labelsImage}
                          overlays={overlays}
                          uncertainty={uncImage}
                          view={view}
                          onViewChange={setView}
                          tool={canAnnotate ? tool : tool === "brush" || tool === "erase" || tool === "boundary" ? "probe" : tool}
                          brushRadius={radius}
                          contrast={contrast}
                          brightness={brightness}
                          onStroke={onStroke}
                          onStrokeEnd={onStrokeEnd}
                          onPointClick={onPointClick}
                          onHover={setHover}
                          label={viewerLabel}
                          status={viewerStatus}
                          controlPoints={controlPoints}
                          scaleBarLabel={scaleBarLabel}
                          scaleBarPx={scaleBarPx}
                        />
                      )}
                    </div>

                    {/* Cursor Readout Strip */}
                    <div className="tabular flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-viewer-line bg-viewer-2 px-3.5 py-1.5 text-[11px] text-viewer-muted">
                      {hover ? (
                        <>
                          <span>
                            x: <strong className="text-white">{hover[0]}</strong>, y: <strong className="text-white">{hover[1]}</strong>
                          </span>
                          {img.geometry.calibration_verified && (
                            <span>
                              {(hover[0] * sp[0]!).toFixed(2)} mm × {(hover[1] * sp[1]!).toFixed(2)} mm
                            </span>
                          )}
                          <span>
                            Layer:{" "}
                            <strong className="text-white">
                              {hoverLabel === undefined
                                ? "—"
                                : hoverLabel === 0
                                  ? "Unlabelled"
                                  : (bands.find((b) => b.band === hoverLabel - 1)?.name ?? `Band ${hoverLabel - 1}`)}
                            </strong>
                          </span>
                          {hoverUnc != null && (
                            <span>
                              Uncertainty: <strong className="text-accent">{hoverUnc.toFixed(3)}</strong>
                            </span>
                          )}
                        </>
                      ) : (
                        <span>Scroll to zoom · Hold Space &amp; drag to pan · Arrow keys step B-scans</span>
                      )}
                    </div>
                  </div>

                  {/* Screen 4 Vertical Color Legend Bar right next to canvas */}
                  {activeTab === "uncertainty" && (
                    <div className="hidden flex-col items-center justify-between py-2 sm:flex">
                      <span className="text-[11px] font-semibold text-ink">High</span>
                      <div
                        aria-hidden="true"
                        className="my-2 w-4 flex-1 rounded-full border border-line"
                        style={{
                          background: colormapCss(colormap).replace("90deg", "0deg"),
                        }}
                      />
                      <span className="text-[11px] font-semibold text-muted">Low</span>
                    </div>
                  )}
                </div>

                {/* Bottom Controls Bar (Screen 3 toggles OR Screen 4 view pills) */}
                <div className="mt-3 flex flex-wrap items-center justify-between gap-3 border-t border-line pt-3">
                  {activeTab === "uncertainty" ? (
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-xs font-semibold text-muted">View:</span>
                      {(
                        [
                          { id: "overlay", label: "Uncertainty Map", k: "entropy" },
                          { id: "entropy", label: "Predictive Entropy", k: "entropy" },
                          { id: "mutual_information", label: "Mutual Information", k: "mutual_information" },
                          { id: "variance_na", label: "Predictive Variance", k: "entropy" },
                        ] as const
                      ).map((opt) => (
                        <button
                          key={opt.id}
                          type="button"
                          onClick={() => {
                            setUncViewMode(opt.id);
                            if (opt.id !== "variance_na") setKind(opt.k);
                          }}
                          className={`cursor-pointer rounded-lg px-3 py-1.5 text-xs font-semibold transition-all ${
                            uncViewMode === opt.id
                              ? "bg-lavender text-violet ring-1 ring-violet/30"
                              : "bg-porcelain text-ink-2 hover:bg-wash"
                          }`}
                        >
                          {opt.label}
                        </button>
                      ))}
                    </div>
                  ) : (
                    <div className="flex flex-wrap items-center gap-4">
                      <div className="flex items-center gap-2">
                        <Switch label="Show Uncertainty" checked={showUnc} onChange={setShowUnc} disabled={!prediction.data} />
                        <span className="text-xs font-medium text-ink">Show Uncertainty</span>
                      </div>
                      <div className="flex items-center gap-2">
                        <Switch label="Overlay" checked={fill || outline} onChange={(on) => { setFill(on); setOutline(on); }} disabled={noSegmentation} />
                        <span className="text-xs font-medium text-ink">Overlay</span>
                      </div>
                      <div className="flex items-center gap-2">
                        <Switch
                          label="Difference"
                          checked={showDiffToggle}
                          onChange={setShowDiffToggle}
                          disabled={source?.kind !== "annotation"}
                        />
                        <span className="text-xs font-medium text-ink">Difference</span>
                      </div>
                    </div>
                  )}
                </div>
              </div>
            )}

            {/* B-scan Volume Uncertainty Spine */}
            {n > 0 && (
              <div className="dicnn-card px-4 py-3">
                <UncertaintySpine values={spineValues} current={k} onSelect={setK} edited={new Set(dirty)} colormap={colormap} max={spineMax} />
              </div>
            )}
          </div>

          {/* Right Context-Specific Inspector Rail */}
          <aside className="flex flex-col gap-4" aria-label="Workspace inspector">
            {activeTab === "segmentation" && (
              <LayersPanel
                bands={bands}
                visible={visible}
                setVisible={setVisible}
                fill={fill}
                setFill={setFill}
                outline={outline}
                setOutline={setOutline}
                opacity={opacity}
                setOpacity={setOpacity}
                plane={current && basePlane ? { values: current, width: basePlane.width, height: basePlane.height } : undefined}
                axialUm={img.geometry.calibration_verified && sp[1] ? sp[1] * 1000 : null}
                prediction={prediction.data}
              />
            )}

            {activeTab === "uncertainty" && (
              <>
                <UncertaintyPanel
                  prediction={prediction.data}
                  show={uncViewMode !== "variance_na"}
                  setShow={(on) => setUncViewMode(on ? "overlay" : "variance_na")}
                  kind={kind}
                  setKind={(v) => setKind(v as "entropy" | "mutual_information")}
                  colormap={colormap}
                  setColormap={setColormap}
                  opacity={uncOpacity}
                  setOpacity={setUncOpacity}
                  threshold={threshold}
                  setThreshold={setThreshold}
                  probe={hoverUnc}
                  k={k}
                  onSelect={setK}
                  highUncPercent={highUncPercent}
                  regionsCount={
                    regions.data
                      ? regions.data.anatomical_findings_total + regions.data.uncertainty_ranking.length
                      : null
                  }
                />
                <RegionsPanel
                  data={regions.data}
                  loading={regions.isPending}
                  error={regions.error}
                  top={regionsTop}
                  setTop={setRegionsTop}
                  colormap={colormap}
                  onSelect={selectRegion}
                  selected={selectedRegion}
                />
              </>
            )}

            {activeTab === "annotation" && (
              <>
                <AnnotatePanel
                  bands={bands}
                  tool={tool}
                  setTool={setTool}
                  activeBand={activeBand}
                  setActiveBand={setActiveBand}
                  boundary={boundary}
                  setBoundary={setBoundary}
                  radius={radius}
                  setRadius={setRadius}
                  canUndo={!!undoStack.current.get(k)?.length}
                  canRedo={!!redoStack.current.get(k)?.length}
                  undo={undo}
                  redo={redo}
                  revert={revert}
                  onSmooth={handleSmoothBoundary}
                  controlPointsCount={controlPoints.length}
                  onApplyPoints={applyControlCurve}
                  onClearPoints={() => setControlPoints([])}
                  edited={dirty}
                  onSelect={setK}
                  note={note}
                  setNote={setNote}
                  onSave={save}
                  saving={saving}
                  canAnnotate={canAnnotate}
                  baseLabel={sources.find((s) => s.value === sourceKey)?.label ?? "—"}
                />
                <ReviewPanel
                  key={selectedAnnotation?.annotation_id ?? "none"}
                  annotation={selectedAnnotation}
                  me={me?.user.username ?? ""}
                  canReview={can("annotation:review")}
                  onAction={reviewAction}
                  busy={reviewBusy}
                  onSelect={setK}
                  onOpenVersion={(aid) => changeSource(`annotation:${aid}`)}
                />
              </>
            )}

            {activeTab === "comparison" && (
              <ComparePanel
                annotation={selectedAnnotation}
                bands={bands}
                onSelect={setK}
                unsaved={dirty}
                planeAgreement={planeAgreement}
              />
            )}
          </aside>
        </div>
      )}

      {/* Run Segmentation Modal */}
      <RunDialog
        open={runOpen}
        onClose={() => setRunOpen(false)}
        imageId={imageId}
        onDone={(pid) => {
          const next = new URLSearchParams(params);
          next.delete("annotation");
          next.set("prediction", pid);
          setParams(next);
        }}
      />

      {/* Unsaved Edits Confirmation Modal */}
      <Dialog
        open={blocked !== null}
        onClose={() => setBlocked(null)}
        title="Discard unsaved edits?"
        description={`You have unsaved edits on ${dirty.length} B-scan${dirty.length === 1 ? "" : "s"}.`}
        footer={
          <>
            <Button onClick={() => setBlocked(null)}>Keep editing</Button>
            <Button
              variant="danger"
              onClick={() => {
                edits.current.clear();
                bases.current.clear();
                const value = blocked!;
                setBlocked(null);
                applySource(value);
              }}
            >
              Discard edits
            </Button>
          </>
        }
      >
        <p className="text-sm text-ink-2">Switching the active model output or revision will discard unsaved strokes. Save as a draft first to keep your changes.</p>
      </Dialog>
    </Page>
  );
}

function RunDialog({ open, onClose, imageId, onDone }: { open: boolean; onClose: () => void; imageId: string; onDone: (predictionId: string) => void }) {
  const qc = useQueryClient();
  const { notify } = useToast();
  const [samples, setSamples] = useState(10);
  const [seed, setSeed] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = async () => {
    setBusy(true);
    setError(null);
    try {
      const p = await api.post(`/images/${imageId}/predictions`, { n_samples: samples, seed }, { schema: PredictionSchema });
      await qc.invalidateQueries({ queryKey: keys.image(imageId) });
      void qc.invalidateQueries({ queryKey: keys.dashboard });
      notify(`Segmentation completed in ${p.metadata.inference_seconds.toFixed(1)} s.`);
      onDone(p.prediction_id);
      onClose();
    } catch (err) {
      setError(err instanceof ApiError ? err.userMessage : "Segmentation failed.");
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog
      open={open}
      onClose={busy ? () => undefined : onClose}
      title="Run AI Segmentation"
      description="Executes the active champion model with Monte Carlo Dropout uncertainty estimation."
      footer={
        <>
          <Button onClick={onClose} disabled={busy}>
            Cancel
          </Button>
          <Button variant="primary" onClick={run} busy={busy}>
            {busy ? "Segmenting…" : "Run Segmentation"}
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-4">
        {error && <Notice tone="danger">{error}</Notice>}
        <div className="grid grid-cols-2 gap-4">
          <Field label="Monte Carlo samples" htmlFor="samples" hint="Higher counts yield smoother uncertainty maps.">
            <Input id="samples" type="number" min={2} max={50} value={samples} onChange={(e) => setSamples(Number(e.target.value))} />
          </Field>
          <Field label="Random seed" htmlFor="seed" hint="Fixed seed guarantees deterministic inference.">
            <Input id="seed" type="number" min={0} value={seed} onChange={(e) => setSeed(Number(e.target.value))} />
          </Field>
        </div>
      </div>
    </Dialog>
  );
}
