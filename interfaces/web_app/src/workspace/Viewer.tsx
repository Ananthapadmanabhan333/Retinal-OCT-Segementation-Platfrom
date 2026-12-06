import { useEffect, useMemo, useRef, useState, type PointerEvent as RPointerEvent } from "react";

export type View = { scale: number; tx: number; ty: number };
export type Tool = "pan" | "brush" | "erase" | "probe" | "boundary" | "add_point" | "delete_point";
export type Overlay = { x0: number; x1: number; y0?: number; y1?: number; colour: string; selected?: boolean };
type Pt = [number, number];

function toCanvas(image: ImageData | null): HTMLCanvasElement | null {
  if (!image) return null;
  const c = document.createElement("canvas");
  c.width = image.width;
  c.height = image.height;
  c.getContext("2d")!.putImageData(image, 0, 0);
  return c;
}

export function fitView(cw: number, ch: number, w: number, h: number): View {
  const scale = Math.max(0.05, Math.min(cw / w, ch / h) * 0.96);
  return { scale, tx: (cw - w * scale) / 2, ty: (ch - h * scale) / 2 };
}

/**
 * High-performance Canvas OCT viewer.
 * Pixels are drawn without smoothing when magnified so layer boundaries stay bit-exact.
 * Supports zoom at cursor, pan (tool, middle-click or Space), contrast/brightness adjustment,
 * layer & uncertainty overlays, review region boxes, and boundary control points.
 */
export function Viewer({
  width,
  height,
  intensity,
  labels,
  uncertainty,
  view,
  onViewChange,
  tool,
  brushRadius,
  contrast = 1,
  brightness = 1,
  onStroke,
  onStrokeEnd,
  onPointClick,
  onHover,
  label,
  status,
  overlays = [],
  controlPoints = [],
  scaleBarLabel,
  scaleBarPx,
}: {
  width: number;
  height: number;
  intensity: ImageBitmap | undefined;
  labels: ImageData | null;
  uncertainty: ImageData | null;
  view: View | null;
  onViewChange: (view: View) => void;
  tool: Tool;
  brushRadius: number;
  contrast?: number;
  brightness?: number;
  onStroke?: (from: Pt, to: Pt) => void;
  onStrokeEnd?: () => void;
  onPointClick?: (pt: Pt) => void;
  onHover?: (pt: Pt | null) => void;
  label: string;
  status?: React.ReactNode;
  overlays?: Overlay[];
  controlPoints?: Pt[];
  scaleBarLabel?: string;
  scaleBarPx?: number;
}) {
  const wrap = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [size, setSize] = useState({ w: 0, h: 0 });
  const [cursor, setCursor] = useState<Pt | null>(null);
  const [space, setSpace] = useState(false);
  const drag = useRef<{ mode: "pan" | "paint"; start: Pt; view: View; last: Pt } | null>(null);
  const labelCanvas = useMemo(() => toCanvas(labels), [labels]);
  const uncCanvas = useMemo(() => toCanvas(uncertainty), [uncertainty]);

  useEffect(() => {
    const el = wrap.current;
    if (!el) return;
    const ro = new ResizeObserver(([entry]) => {
      const r = entry!.contentRect;
      setSize({ w: Math.floor(r.width), h: Math.floor(r.height) });
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const v = useMemo(() => view ?? (size.w && width ? fitView(size.w, size.h, width, height) : null), [view, size, width, height]);

  useEffect(() => {
    const down = (e: KeyboardEvent) =>
      e.code === "Space" && !(e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement) && setSpace(true);
    const up = (e: KeyboardEvent) => e.code === "Space" && setSpace(false);
    window.addEventListener("keydown", down);
    window.addEventListener("keyup", up);
    return () => {
      window.removeEventListener("keydown", down);
      window.removeEventListener("keyup", up);
    };
  }, []);

  useEffect(() => {
    const c = canvas.current;
    if (!c || !v || !size.w) return;
    const dpr = window.devicePixelRatio || 1;
    c.width = size.w * dpr;
    c.height = size.h * dpr;
    const ctx = c.getContext("2d")!;
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.fillStyle = "#0A0B1A";
    ctx.fillRect(0, 0, c.width, c.height);
    ctx.setTransform(dpr * v.scale, 0, 0, dpr * v.scale, dpr * v.tx, dpr * v.ty);

    if (intensity) {
      ctx.save();
      ctx.imageSmoothingEnabled = v.scale < 1;
      ctx.imageSmoothingQuality = "high";
      if (contrast !== 1 || brightness !== 1) {
        ctx.filter = `contrast(${contrast}) brightness(${brightness})`;
      }
      ctx.drawImage(intensity, 0, 0, width, height);
      ctx.restore();
    }

    ctx.imageSmoothingEnabled = false;
    if (uncCanvas) ctx.drawImage(uncCanvas, 0, 0, width, height);
    if (labelCanvas) ctx.drawImage(labelCanvas, 0, 0, width, height);

    // Subtle image frame
    ctx.lineWidth = 1 / v.scale;
    ctx.strokeStyle = "rgba(196, 181, 253, 0.22)";
    ctx.strokeRect(0, 0, width, height);

    // Review region boxes
    for (const o of overlays) {
      ctx.lineWidth = (o.selected ? 2.5 : 1.35) / v.scale;
      ctx.strokeStyle = o.colour;
      ctx.setLineDash(o.selected ? [] : [5 / v.scale, 4 / v.scale]);
      ctx.strokeRect(o.x0, o.y0 ?? 0, o.x1 - o.x0, (o.y1 ?? height) - (o.y0 ?? 0));
      ctx.setLineDash([]);
    }

    // Boundary control points (Add Point / Delete Point)
    if (controlPoints.length > 0) {
      const sorted = [...controlPoints].sort((a, b) => a[0] - b[0]);
      ctx.beginPath();
      sorted.forEach((pt, idx) => {
        if (idx === 0) ctx.moveTo(pt[0], pt[1]);
        else ctx.lineTo(pt[0], pt[1]);
      });
      ctx.lineWidth = 1.75 / v.scale;
      ctx.strokeStyle = "#A78BFA";
      ctx.stroke();

      for (const pt of sorted) {
        ctx.beginPath();
        ctx.arc(pt[0], pt[1], 4.5 / v.scale, 0, Math.PI * 2);
        ctx.fillStyle = "#FFFFFF";
        ctx.fill();
        ctx.lineWidth = 2 / v.scale;
        ctx.strokeStyle = "#7028E8";
        ctx.stroke();
      }
    }

    // Tool cursors
    if (cursor && tool === "boundary") {
      ctx.lineWidth = 1.5 / v.scale;
      ctx.strokeStyle = "#A78BFA";
      ctx.beginPath();
      ctx.moveTo(cursor[0] - 14, cursor[1] + 0.5);
      ctx.lineTo(cursor[0] + 15, cursor[1] + 0.5);
      ctx.stroke();
    }
    if (cursor && (tool === "brush" || tool === "erase")) {
      ctx.beginPath();
      ctx.arc(cursor[0] + 0.5, cursor[1] + 0.5, brushRadius, 0, Math.PI * 2);
      ctx.lineWidth = 1.5 / v.scale;
      ctx.strokeStyle = tool === "erase" ? "rgba(255,255,255,0.9)" : "#A78BFA";
      ctx.setLineDash(tool === "erase" ? [4 / v.scale, 3 / v.scale] : []);
      ctx.stroke();
      ctx.setLineDash([]);
    }
  }, [v, size, intensity, labelCanvas, uncCanvas, width, height, cursor, tool, brushRadius, contrast, brightness, overlays, controlPoints]);

  const toImage = (e: { clientX: number; clientY: number }): Pt | null => {
    const rect = canvas.current?.getBoundingClientRect();
    if (!rect || !v) return null;
    return [(e.clientX - rect.left - v.tx) / v.scale, (e.clientY - rect.top - v.ty) / v.scale];
  };
  const inside = (p: Pt) => p[0] >= 0 && p[1] >= 0 && p[0] < width && p[1] < height;

  useEffect(() => {
    const c = canvas.current;
    if (!c) return;
    const onWheel = (e: WheelEvent) => {
      if (!v) return;
      e.preventDefault();
      const rect = c.getBoundingClientRect();
      const mx = e.clientX - rect.left;
      const my = e.clientY - rect.top;
      const factor = Math.exp(-e.deltaY * 0.0015);
      const scale = Math.min(40, Math.max(0.1, v.scale * factor));
      const k = scale / v.scale;
      onViewChange({ scale, tx: mx - (mx - v.tx) * k, ty: my - (my - v.ty) * k });
    };
    c.addEventListener("wheel", onWheel, { passive: false });
    return () => c.removeEventListener("wheel", onWheel);
  }, [v, onViewChange]);

  const onDown = (e: RPointerEvent) => {
    if (!v) return;
    const p = toImage(e);
    if (!p) return;
    const panning = tool === "pan" || e.button === 1 || space;
    if (panning) {
      drag.current = { mode: "pan", start: [e.clientX, e.clientY], view: v, last: p };
    } else if ((tool === "add_point" || tool === "delete_point") && e.button === 0 && onPointClick) {
      if (inside(p)) onPointClick(p);
      return;
    } else if ((tool === "brush" || tool === "erase" || tool === "boundary") && e.button === 0 && onStroke) {
      drag.current = { mode: "paint", start: p, view: v, last: p };
      onStroke(p, p);
    } else return;
    (e.target as HTMLElement).setPointerCapture(e.pointerId);
  };

  const onMove = (e: RPointerEvent) => {
    const p = toImage(e);
    const pix: Pt | null = p && inside(p) ? [Math.floor(p[0]), Math.floor(p[1])] : null;
    setCursor(pix);
    onHover?.(pix);
    const d = drag.current;
    if (!d || !p) return;
    if (d.mode === "pan") onViewChange({ ...d.view, tx: d.view.tx + e.clientX - d.start[0], ty: d.view.ty + e.clientY - d.start[1] });
    else {
      onStroke?.(d.last, p);
      d.last = p;
    }
  };

  const onUp = () => {
    if (drag.current?.mode === "paint") onStrokeEnd?.();
    drag.current = null;
  };

  const cursorStyle =
    tool === "pan" || space
      ? drag.current?.mode === "pan"
        ? "grabbing"
        : "grab"
      : tool === "probe" || tool === "add_point" || tool === "delete_point"
        ? "crosshair"
        : tool === "boundary"
          ? "row-resize"
          : "none";

  const renderedScaleBarWidth = v && scaleBarPx ? Math.max(24, Math.min(140, Math.round(scaleBarPx * v.scale))) : null;

  return (
    <div ref={wrap} className="relative h-full min-h-0 w-full overflow-hidden bg-viewer">
      <canvas
        ref={canvas}
        role="img"
        aria-label={label}
        style={{ width: size.w, height: size.h, cursor: cursorStyle, touchAction: "none" }}
        onPointerDown={onDown}
        onPointerMove={onMove}
        onPointerUp={onUp}
        onPointerCancel={onUp}
        onPointerLeave={() => {
          setCursor(null);
          onHover?.(null);
        }}
        onContextMenu={(e) => e.preventDefault()}
      />
      {scaleBarLabel && renderedScaleBarWidth && (
        <div className="pointer-events-none absolute right-3.5 bottom-3 flex flex-col items-end gap-1">
          <span className="tabular text-[11px] font-medium text-white/85 drop-shadow">{scaleBarLabel}</span>
          <div className="h-[2.5px] rounded-full bg-white/85 shadow" style={{ width: renderedScaleBarWidth }} />
        </div>
      )}
      {status && <div className="pointer-events-none absolute inset-0 grid place-items-center">{status}</div>}
    </div>
  );
}
