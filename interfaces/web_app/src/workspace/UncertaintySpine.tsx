import type { KeyboardEvent } from "react";
import { colourAt, type ColormapName } from "@/lib/labels";

/**
 * Interactive volume B-scan navigator coloured by mean normalised retinal uncertainty.
 */
export function UncertaintySpine({ values, current, onSelect, edited, colormap, max }: {
  values: (number | null)[];
  current: number;
  onSelect: (k: number) => void;
  edited: Set<number>;
  colormap: ColormapName;
  max: number;
}) {
  const n = values.length;
  const onKey = (e: KeyboardEvent) => {
    const step = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : e.key === "PageDown" ? 10 : e.key === "PageUp" ? -10 : 0;
    if (e.key === "Home") onSelect(0);
    else if (e.key === "End") onSelect(n - 1);
    else if (step) onSelect(Math.max(0, Math.min(n - 1, current + step)));
    else return;
    e.preventDefault();
  };
  const scale = max > 0 ? max : 1;
  return (
    <div className="flex flex-col gap-1.5">
      <div
        role="slider"
        tabIndex={0}
        aria-label="B-scan"
        aria-valuemin={1}
        aria-valuemax={n}
        aria-valuenow={current + 1}
        aria-valuetext={`B-scan ${current + 1} of ${n}${values[current] != null ? `, mean retinal uncertainty ${values[current]!.toFixed(3)}` : ""}`}
        onKeyDown={onKey}
        className="relative flex h-7 cursor-pointer items-stretch gap-px overflow-hidden rounded-lg border border-viewer-line bg-viewer focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-violet"
        onClick={(e) => {
          const rect = e.currentTarget.getBoundingClientRect();
          onSelect(Math.max(0, Math.min(n - 1, Math.floor(((e.clientX - rect.left) / rect.width) * n))));
        }}
      >
        {values.map((v, k) => (
          <div
            key={k}
            title={`B-scan ${k + 1}: ${v == null ? "no retina predicted" : `mean entropy ${v.toFixed(3)}`}${edited.has(k) ? " (edited)" : ""}`}
            className="relative flex-1"
            style={{ background: v == null ? "#1E2042" : colourAt(colormap, Math.min(1, v / scale)) }}
          >
            {edited.has(k) && <span className="absolute top-0.5 left-1/2 h-1.5 w-1.5 -translate-x-1/2 rounded-full bg-white shadow" />}
          </div>
        ))}
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -inset-y-0.5 rounded-[3px] border-2 border-white shadow-[0_0_8px_rgba(112,40,232,0.85)]"
          style={{ left: `calc(${(current / n) * 100}% - 1px)`, width: `calc(${100 / n}% + 2px)`, minWidth: 6 }}
        />
      </div>
      <div className="flex flex-wrap items-baseline justify-between gap-2 text-[11px] text-muted">
        <span className="tabular font-semibold text-ink">
          B-scan {current + 1} / {n}
        </span>
        <span>
          Volume uncertainty spine (0 to {scale.toFixed(3)}) · click or press arrow keys to step
        </span>
      </div>
    </div>
  );
}
