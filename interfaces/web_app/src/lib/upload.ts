import { createSHA256 } from "hash-wasm";
import { api, ApiError, request } from "./api";

export const FORMATS: Record<string, string> = {
  ".nrrd": "nrrd",
  ".nii.gz": "nii.gz",
  ".nii": "nii",
  ".mha": "mha",
  ".tiff": "tiff",
  ".tif": "tif",
  ".png": "png",
};
export const ACCEPT = Object.keys(FORMATS).join(",");

/** Supported volume format from the file name, or an explanation why not. */
export function detectFormat(name: string): { format: string } | { error: string } {
  const lower = name.toLowerCase();
  if (lower.endsWith(".dcm") || lower.endsWith(".dicom")) {
    return { error: "DICOM files are not accepted: they carry patient identifiers and no de-identification step exists yet. Export the volume as NRRD or NIfTI without identifiers." };
  }
  if (lower.endsWith(".nhdr") || lower.endsWith(".mhd")) {
    return { error: "Detached-header formats (.nhdr, .mhd) need two files. Save the volume as a single .nrrd or .mha file." };
  }
  const suffix = Object.keys(FORMATS).sort((a, b) => b.length - a.length).find((s) => lower.endsWith(s));
  return suffix ? { format: FORMATS[suffix]! } : { error: `Unsupported file type. Accepted: ${Object.keys(FORMATS).join(", ")}.` };
}

export type UploadPhase = "hashing" | "uploading" | "verifying" | "registering" | "segmenting";
export type UploadProgress = { phase: UploadPhase; done: number; total: number };

const READ_BLOCK = 4 * 2 ** 20;

/** SHA-256 of a file, streamed in blocks (works for files larger than memory allows). */
export async function sha256File(file: Blob, onProgress?: (done: number) => void, signal?: AbortSignal): Promise<string> {
  const hasher = await createSHA256();
  hasher.init();
  for (let offset = 0; offset < file.size; offset += READ_BLOCK) {
    if (signal?.aborted) throw new DOMException("aborted", "AbortError");
    const chunk = new Uint8Array(await file.slice(offset, offset + READ_BLOCK).arrayBuffer());
    hasher.update(chunk);
    onProgress?.(Math.min(offset + READ_BLOCK, file.size));
  }
  return `sha256:${hasher.digest("hex")}`;
}

type UploadRecord = { upload_id: string; chunk_size?: number; max_chunk_size?: number; received: number; status: string };

/**
 * Chunked, resumable, hash-verified upload. A lost response is recovered by asking the
 * server how much it received (409 tells the client where to resume).
 */
export async function uploadFile(
  file: File,
  kind: "image" | "annotation",
  onProgress: (p: UploadProgress) => void,
  signal?: AbortSignal,
): Promise<UploadRecord> {
  const detected = detectFormat(file.name);
  if ("error" in detected) throw new ApiError(422, "invalid", detected.error);
  onProgress({ phase: "hashing", done: 0, total: file.size });
  const sha256 = await sha256File(file, (done) => onProgress({ phase: "hashing", done, total: file.size }), signal);
  const created = await api.post<UploadRecord>("/uploads", { size: file.size, sha256, kind, format: detected.format }, { signal });
  const step = Math.min(created.chunk_size ?? 8 * 2 ** 20, created.max_chunk_size ?? 16 * 2 ** 20);
  let offset = 0;
  let retries = 0;
  while (offset < file.size) {
    if (signal?.aborted) throw new DOMException("aborted", "AbortError");
    try {
      const res = await request<{ received: number }>("PUT", `/uploads/${created.upload_id}?offset=${offset}`, {
        raw: file.slice(offset, offset + step),
        signal,
      });
      offset = res.received;
      retries = 0;
    } catch (err) {
      if (!(err instanceof ApiError) || (err.status !== 0 && err.status !== 409 && err.status < 500) || retries >= 4) throw err;
      retries += 1;
      await new Promise((r) => setTimeout(r, 400 * 2 ** retries));
      const status = await api.get<UploadRecord>(`/uploads/${created.upload_id}`, { signal });
      if (status.status !== "open") throw err;
      offset = status.received;
    }
    onProgress({ phase: "uploading", done: offset, total: file.size });
  }
  onProgress({ phase: "verifying", done: file.size, total: file.size });
  return api.post<UploadRecord>(`/uploads/${created.upload_id}/complete`, undefined, { signal });
}
