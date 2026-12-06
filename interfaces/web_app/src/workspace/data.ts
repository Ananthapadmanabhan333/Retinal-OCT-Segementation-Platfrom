import { useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { fetchBitmap } from "@/lib/api";
import { channel } from "@/lib/labels";

export type Plane = { values: Uint8Array; width: number; height: number };

/** Decode a server PNG into its single channel (labels or quantised uncertainty). */
export async function fetchPlane(path: string, signal?: AbortSignal): Promise<Plane> {
  const bitmap = await fetchBitmap(path, signal, true);
  const canvas = new OffscreenCanvas(bitmap.width, bitmap.height);
  const ctx = canvas.getContext("2d", { willReadFrequently: true })!;
  ctx.drawImage(bitmap, 0, 0);
  const data = ctx.getImageData(0, 0, bitmap.width, bitmap.height, { colorSpace: "srgb" });
  bitmap.close();
  return { values: channel(data), width: data.width, height: data.height };
}

export type LabelSource = { kind: "prediction"; id: string } | { kind: "annotation"; id: string };

export const intensityPath = (imageId: string, k: number) => `/images/${imageId}/bscans/${k}.png`;
export const labelsPath = (src: LabelSource, k: number) =>
  src.kind === "prediction" ? `/predictions/${src.id}/bscans/${k}/labels.png` : `/annotations/${src.id}/bscans/${k}/labels.png`;
export const uncertaintyPath = (predictionId: string, k: number, kind: string) => `/predictions/${predictionId}/bscans/${k}/uncertainty.png?kind=${kind}`;

const immutable = { staleTime: Infinity, gcTime: 10 * 60_000, retry: 1 } as const;

export function useIntensity(imageId: string, k: number) {
  return useQuery({ queryKey: ["png", intensityPath(imageId, k)], queryFn: ({ signal }) => fetchBitmap(intensityPath(imageId, k), signal), ...immutable });
}

export function usePlanes(source: LabelSource | null, predictionId: string | null, k: number, kind: string) {
  const [labels, uncertainty] = useQueries({
    queries: [
      { queryKey: ["plane", source ? labelsPath(source, k) : null], queryFn: ({ signal }) => fetchPlane(labelsPath(source!, k), signal), enabled: !!source, ...immutable },
      {
        queryKey: ["plane", predictionId ? uncertaintyPath(predictionId, k, kind) : null],
        queryFn: ({ signal }) => fetchPlane(uncertaintyPath(predictionId!, k, kind), signal),
        enabled: !!predictionId,
        ...immutable,
      },
    ],
  });
  return { labels: labels!, uncertainty: uncertainty! };
}

/** Warm the cache for the neighbouring B-scans so stepping through the volume feels immediate. */
export function usePrefetchNeighbours(imageId: string, source: LabelSource | null, predictionId: string | null, k: number, n: number, kind: string) {
  const qc = useQueryClient();
  useEffect(() => {
    const t = setTimeout(() => {
      for (const j of [k + 1, k - 1, k + 2]) {
        if (j < 0 || j >= n) continue;
        void qc.prefetchQuery({ queryKey: ["png", intensityPath(imageId, j)], queryFn: () => fetchBitmap(intensityPath(imageId, j)), ...immutable });
        if (source) void qc.prefetchQuery({ queryKey: ["plane", labelsPath(source, j)], queryFn: () => fetchPlane(labelsPath(source, j)), ...immutable });
        if (predictionId)
          void qc.prefetchQuery({ queryKey: ["plane", uncertaintyPath(predictionId, j, kind)], queryFn: () => fetchPlane(uncertaintyPath(predictionId, j, kind)), ...immutable });
      }
    }, 150);
    return () => clearTimeout(t);
  }, [qc, imageId, source, predictionId, k, n, kind]);
}
