/**
 * Label maps and colour maps for the viewer.
 *
 * Label transport encoding (ADR-0017/0018): pixel value = band + 1; 0 = unlabelled.
 * Uncertainty PNGs carry normalised scores quantised to 0..255.
 */

export type Band = { band: number; id: string; name: string; colour: string; defaultVisible: boolean };

const NAMES: Record<string, string> = {
  vitreous: "Vitreous (above ILM)",
  ilm_opl: "ILM to OPL (RNFL–INL)",
  opl_isos: "OPL to IS/OS (OPL, ONL, IS)",
  os: "Photoreceptor outer segments",
  rpe: "RPE to Bruch's membrane",
  sub_rpe: "Below RPE",
};
// Okabe–Ito palette: distinguishable with the common colour-vision deficiencies.
const COLOURS: Record<string, string> = {
  vitreous: "#6b7780",
  ilm_opl: "#e69f00",
  opl_isos: "#009e73",
  os: "#56b4e9",
  rpe: "#d55e00",
  sub_rpe: "#cc79a7",
};
const FALLBACK = ["#f0e442", "#0072b2", "#999999"];
const HIDDEN = new Set(["vitreous", "sub_rpe"]);

export function bandsFrom(mapping: Record<string, string>): Band[] {
  return Object.entries(mapping)
    .map(([k, id]) => ({ band: Number(k), id }))
    .sort((a, b) => a.band - b.band)
    .map(({ band, id }, i) => ({
      band,
      id,
      name: NAMES[id] ?? id,
      colour: COLOURS[id] ?? FALLBACK[i % FALLBACK.length]!,
      defaultVisible: !HIDDEN.has(id),
    }));
}

export function hexToRgb(hex: string): [number, number, number] {
  const v = parseInt(hex.slice(1), 16);
  return [(v >> 16) & 255, (v >> 8) & 255, v & 255];
}

const VIRIDIS_STOPS = ["#440154", "#482878", "#3e4989", "#31688e", "#26828e", "#1f9e89", "#35b779", "#6ece58", "#fde725"];
const MAGMA_STOPS = ["#000004", "#1c1044", "#4f127b", "#812581", "#b5367a", "#e55964", "#fb8761", "#fec287", "#fcfdbf"];

function buildLut(stops: string[]): Uint8ClampedArray {
  const rgb = stops.map(hexToRgb);
  const lut = new Uint8ClampedArray(256 * 3);
  for (let i = 0; i < 256; i++) {
    const t = (i / 255) * (rgb.length - 1);
    const lo = Math.floor(t);
    const hi = Math.min(lo + 1, rgb.length - 1);
    const f = t - lo;
    for (let c = 0; c < 3; c++) lut[i * 3 + c] = rgb[lo]![c]! * (1 - f) + rgb[hi]![c]! * f;
  }
  return lut;
}

export const COLORMAPS = { viridis: buildLut(VIRIDIS_STOPS), magma: buildLut(MAGMA_STOPS) } as const;
export type ColormapName = keyof typeof COLORMAPS;

export function colormapCss(name: ColormapName): string {
  const stops = name === "viridis" ? VIRIDIS_STOPS : MAGMA_STOPS;
  return `linear-gradient(90deg, ${stops.join(", ")})`;
}

export function colourAt(name: ColormapName, value: number): string {
  const lut = COLORMAPS[name];
  const i = Math.max(0, Math.min(255, Math.round(value * 255)));
  return `rgb(${lut[i * 3]}, ${lut[i * 3 + 1]}, ${lut[i * 3 + 2]})`;
}

/** Single-channel values from decoded RGBA image data. */
export function channel(data: ImageData): Uint8Array {
  const out = new Uint8Array(data.width * data.height);
  for (let i = 0; i < out.length; i++) out[i] = data.data[i * 4]!;
  return out;
}

/** True where a pixel's label differs from a 4-neighbour (layer boundaries). */
export function boundaryMask(labels: Uint8Array, width: number, height: number): Uint8Array {
  const mask = new Uint8Array(labels.length);
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const i = y * width + x;
      const v = labels[i]!;
      if ((x + 1 < width && labels[i + 1] !== v) || (y + 1 < height && labels[i + width] !== v)) mask[i] = 1;
    }
  }
  return mask;
}

/** RGBA overlay for visible bands (fill and/or boundary lines). */
export function renderLabels(
  labels: Uint8Array,
  width: number,
  height: number,
  bands: Band[],
  visible: Record<number, boolean>,
  opts: { fill: boolean; outline: boolean; opacity: number },
): ImageData {
  const out = new ImageData(width, height);
  const palette = new Map<number, [number, number, number]>();
  for (const b of bands) if (visible[b.band]) palette.set(b.band + 1, hexToRgb(b.colour));
  const edge = opts.outline ? boundaryMask(labels, width, height) : null;
  const fillAlpha = Math.round(255 * opts.opacity);
  for (let i = 0; i < labels.length; i++) {
    const rgb = palette.get(labels[i]!);
    if (!rgb) continue;
    const isEdge = edge?.[i] === 1;
    if (!opts.fill && !isEdge) continue;
    const o = i * 4;
    out.data[o] = rgb[0];
    out.data[o + 1] = rgb[1];
    out.data[o + 2] = rgb[2];
    out.data[o + 3] = isEdge ? 255 : fillAlpha;
  }
  return out;
}

/** Colour-mapped uncertainty overlay; values below `threshold` (0..1) are transparent. */
export function renderUncertainty(
  values: Uint8Array,
  width: number,
  height: number,
  colormap: ColormapName,
  opacity: number,
  threshold = 0,
): ImageData {
  const lut = COLORMAPS[colormap];
  const out = new ImageData(width, height);
  const cut = Math.round(threshold * 255);
  const alpha = Math.round(255 * opacity);
  for (let i = 0; i < values.length; i++) {
    const v = values[i]!;
    if (v < cut) continue;
    const o = i * 4;
    out.data[o] = lut[v * 3]!;
    out.data[o + 1] = lut[v * 3 + 1]!;
    out.data[o + 2] = lut[v * 3 + 2]!;
    out.data[o + 3] = alpha;
  }
  return out;
}

/** Paint a filled disc of `value` into `labels` (in place). Returns the changed pixel count. */
export function paintDisc(labels: Uint8Array, width: number, height: number, cx: number, cy: number, radius: number, value: number): number {
  let changed = 0;
  const r2 = radius * radius;
  const x0 = Math.max(0, Math.floor(cx - radius));
  const x1 = Math.min(width - 1, Math.ceil(cx + radius));
  const y0 = Math.max(0, Math.floor(cy - radius));
  const y1 = Math.min(height - 1, Math.ceil(cy + radius));
  for (let y = y0; y <= y1; y++) {
    for (let x = x0; x <= x1; x++) {
      const dx = x - cx;
      const dy = y - cy;
      if (dx * dx + dy * dy <= r2) {
        const i = y * width + x;
        if (labels[i] !== value) {
          labels[i] = value;
          changed++;
        }
      }
    }
  }
  return changed;
}

/** Paint along a stroke segment so fast pointer moves leave no gaps. */
export function paintStroke(labels: Uint8Array, width: number, height: number, from: [number, number], to: [number, number], radius: number, value: number): number {
  const dist = Math.hypot(to[0] - from[0], to[1] - from[1]);
  const steps = Math.max(1, Math.ceil(dist / Math.max(1, radius / 2)));
  let changed = 0;
  for (let s = 0; s <= steps; s++) {
    const t = s / steps;
    changed += paintDisc(labels, width, height, from[0] + (to[0] - from[0]) * t, from[1] + (to[1] - from[1]) * t, radius, value);
  }
  return changed;
}

export function countDiff(a: Uint8Array, b: Uint8Array): number {
  let n = 0;
  for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) n++;
  return n;
}

/** Encode labels as a greyscale PNG (base64, no data: prefix) for the edits endpoint. */
export async function labelsToPngBase64(labels: Uint8Array, width: number, height: number): Promise<string> {
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d")!;
  const img = ctx.createImageData(width, height);
  for (let i = 0; i < labels.length; i++) {
    const o = i * 4;
    img.data[o] = img.data[o + 1] = img.data[o + 2] = labels[i]!;
    img.data[o + 3] = 255;
  }
  ctx.putImageData(img, 0, 0);
  const blob: Blob = await new Promise((resolve, reject) =>
    canvas.toBlob((b) => (b ? resolve(b) : reject(new Error("PNG encoding failed"))), "image/png"),
  );
  const bytes = new Uint8Array(await blob.arrayBuffer());
  let binary = "";
  for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(binary);
}

/**
 * Boundary editing (ADR-0019): move the boundary between band `upper` and band `upper + 1` in
 * column `x` so that it starts at row `y`. Only pixels already belonging to one of those two
 * bands are reassigned (rows above `y` -> upper band, rows from `y` -> lower band); every other
 * layer and unlabelled pixel is left untouched. The row is clamped to the two bands' extent.
 */
export function moveBoundary(labels: Uint8Array, width: number, height: number, x: number, y: number, upper: number): number {
  const col = Math.floor(x); // pixel column c covers [c, c + 1) in image coordinates
  if (col < 0 || col >= width) return 0;
  const a = upper + 1;
  const b = upper + 2;
  let first = -1;
  let last = -1;
  for (let r = 0; r < height; r++) {
    const v = labels[r * width + col];
    if (v === a || v === b) {
      if (first < 0) first = r;
      last = r;
    }
  }
  if (first < 0) return 0;
  const target = Math.max(first, Math.min(last + 1, Math.round(y)));
  let changed = 0;
  for (let r = first; r <= last; r++) {
    const i = r * width + col;
    const v = labels[i];
    if (v !== a && v !== b) continue;
    const want = r < target ? a : b;
    if (v !== want) {
      labels[i] = want;
      changed++;
    }
  }
  return changed;
}

/** Apply `moveBoundary` along a pointer stroke, interpolating the row for every column crossed. */
export function boundaryStroke(labels: Uint8Array, width: number, height: number, from: [number, number], to: [number, number], upper: number): number {
  const x0 = Math.floor(from[0]);
  const x1 = Math.floor(to[0]);
  const steps = Math.abs(x1 - x0);
  let changed = 0;
  for (let s = 0; s <= steps; s++) {
    const t = steps === 0 ? 1 : s / steps;
    const x = x0 + Math.sign(x1 - x0) * s;
    changed += moveBoundary(labels, width, height, x, from[1] + (to[1] - from[1]) * t, upper);
  }
  return changed;
}

/** Boundary rows of one B-scan: entry j is the first row whose band is greater than j (NaN if absent). */
export function boundaryRows(labels: Uint8Array, width: number, height: number, nBands: number): Float32Array[] {
  const out = Array.from({ length: nBands - 1 }, () => new Float32Array(width).fill(Number.NaN));
  for (let x = 0; x < width; x++) {
    for (let j = 0; j < nBands - 1; j++) {
      for (let r = 0; r < height; r++) {
        if (labels[r * width + x]! >= j + 2) {
          out[j]![x] = r;
          break;
        }
      }
    }
  }
  return out;
}

/**
 * Smooth the boundary between band `upper` and band `upper + 1` across columns using a centred
 * moving average of half-window `radius`. Only pixels in the two adjacent bands are adjusted.
 */
export function smoothBoundary(labels: Uint8Array, width: number, height: number, upper: number, radius = 6): number {
  const b = upper + 2;
  const rows = new Float32Array(width).fill(Number.NaN);
  for (let x = 0; x < width; x++) {
    for (let r = 0; r < height; r++) {
      const v = labels[r * width + x];
      if (v === b) {
        rows[x] = r;
        break;
      }
    }
  }
  let changed = 0;
  for (let x = 0; x < width; x++) {
    if (!Number.isFinite(rows[x])) continue;
    let sum = 0;
    let count = 0;
    const x0 = Math.max(0, x - radius);
    const x1 = Math.min(width - 1, x + radius);
    for (let k = x0; k <= x1; k++) {
      if (Number.isFinite(rows[k])) {
        sum += rows[k]!;
        count++;
      }
    }
    if (count > 0) {
      changed += moveBoundary(labels, width, height, x, sum / count, upper);
    }
  }
  return changed;
}

/**
 * Apply an ordered list of user control points along the boundary between `upper` and `upper + 1`,
 * linearly interpolating between consecutive sorted control points.
 */
export function applyBoundaryPoints(
  labels: Uint8Array,
  width: number,
  height: number,
  points: [number, number][],
  upper: number,
): number {
  if (points.length === 0) return 0;
  const sorted = [...points].sort((p, q) => p[0] - q[0]);
  if (sorted.length === 1) {
    return moveBoundary(labels, width, height, sorted[0]![0], sorted[0]![1], upper);
  }
  let changed = 0;
  for (let i = 0; i < sorted.length - 1; i++) {
    changed += boundaryStroke(labels, width, height, sorted[i]!, sorted[i + 1]!, upper);
  }
  return changed;
}

/**
 * Compute per-band and foreground Dice & IoU between two single-channel label planes (1-indexed bands; 0 = unlabelled).
 */
export function computePlaneMetrics(
  a: Uint8Array,
  b: Uint8Array,
  bands: Band[],
): {
  overallDice: number | null;
  overallIoU: number | null;
  changedPixels: number;
  perBand: Record<number, { dice: number | null; iou: number | null }>;
} {
  if (a.length !== b.length || a.length === 0) {
    return { overallDice: null, overallIoU: null, changedPixels: 0, perBand: {} };
  }
  let changedPixels = 0;
  const inter = new Map<number, number>();
  const sumA = new Map<number, number>();
  const sumB = new Map<number, number>();
  for (let i = 0; i < a.length; i++) {
    const va = a[i]!;
    const vb = b[i]!;
    if (va !== vb) changedPixels++;
    if (va > 0) sumA.set(va, (sumA.get(va) ?? 0) + 1);
    if (vb > 0) sumB.set(vb, (sumB.get(vb) ?? 0) + 1);
    if (va > 0 && va === vb) inter.set(va, (inter.get(va) ?? 0) + 1);
  }
  const perBand: Record<number, { dice: number | null; iou: number | null }> = {};
  let fgDiceSum = 0;
  let fgIoUSum = 0;
  let fgCount = 0;
  for (const band of bands) {
    const code = band.band + 1;
    const sa = sumA.get(code) ?? 0;
    const sb = sumB.get(code) ?? 0;
    const ix = inter.get(code) ?? 0;
    const denomDice = sa + sb;
    const denomIoU = sa + sb - ix;
    const dice = denomDice > 0 ? (2 * ix) / denomDice : null;
    const iou = denomIoU > 0 ? ix / denomIoU : null;
    perBand[band.band] = { dice, iou };
    if (band.defaultVisible && dice !== null && iou !== null) {
      fgDiceSum += dice;
      fgIoUSum += iou;
      fgCount++;
    }
  }
  return {
    overallDice: fgCount > 0 ? fgDiceSum / fgCount : null,
    overallIoU: fgCount > 0 ? fgIoUSum / fgCount : null,
    changedPixels,
    perBand,
  };
}
