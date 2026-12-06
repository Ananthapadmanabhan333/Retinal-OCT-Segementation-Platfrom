import type { z } from "zod";
import { demoBitmap, demoRequest, isDemoCredentials, isDemoMode } from "./demoAdapter";

const API_BASE = (import.meta.env.VITE_API_URL as string | undefined)?.replace(/\/$/, "") ?? "";
export const API = `${API_BASE}/api/v1`;

/** A normalised API failure. `status` 0 means the server could not be reached. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly detail: string;
  readonly fields: { field: string; message: string }[];

  constructor(status: number, code: string, detail: string, fields: { field: string; message: string }[] = []) {
    super(detail);
    this.status = status;
    this.code = code;
    this.detail = detail;
    this.fields = fields;
  }

  /** Plain-language explanation for the interface. */
  get userMessage(): string {
    switch (this.status) {
      case 0:
        return "The server could not be reached. Check that the DICNN API is running, then try again.";
      case 401:
        return "Your session has ended. Sign in again to continue.";
      case 403:
        return this.detail.startsWith("permission required")
          ? "Your role does not allow this action."
          : this.detail;
      case 413:
        return `The file is larger than the server allows. ${this.detail}`;
      case 503:
        return this.detail;
      default:
        return this.detail || "The request failed.";
    }
  }
}

let csrfToken: string | null = null;
export function setCsrfToken(token: string | null): void {
  csrfToken = token;
}

const listeners = new Set<() => void>();
/** Called when any request comes back 401 (session expired or revoked). */
export function onUnauthorized(fn: () => void): () => void {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

type Options<T> = {
  body?: unknown;
  raw?: BodyInit;
  contentType?: string;
  schema?: z.ZodType<T>;
  signal?: AbortSignal;
  quietUnauthorized?: boolean;
};

export async function request<T = unknown>(method: string, path: string, opts: Options<T> = {}): Promise<T> {
  // Isolated Demo Preview mode: active only after signing in with Demo Preview credentials.
  if (isDemoMode()) {
    const payload = await demoRequest(method, path, opts.body);
    if (opts.schema) {
      const parsed = opts.schema.safeParse(payload);
      if (!parsed.success) {
        console.error("Unexpected Demo API response", path, parsed.error.issues);
        throw new ApiError(200, "invalid_response", "Demo response schema mismatch.");
      }
      return parsed.data;
    }
    return payload as T;
  }

  // Allow explicit Demo Preview login when hosted statically without a FastAPI backend.
  if (method === "POST" && path === "/auth/login" && opts.body && typeof opts.body === "object") {
    const { username = "", password = "" } = opts.body as { username?: string; password?: string };
    if (isDemoCredentials(username, password)) {
      const payload = await demoRequest(method, path, opts.body);
      return (opts.schema ? opts.schema.parse(payload) : payload) as T;
    }
  }

  const headers: Record<string, string> = { Accept: "application/json" };
  let body: BodyInit | undefined;
  if (opts.raw !== undefined) {
    body = opts.raw;
    headers["Content-Type"] = opts.contentType ?? "application/octet-stream";
  } else if (opts.body !== undefined) {
    body = JSON.stringify(opts.body);
    headers["Content-Type"] = "application/json";
  }
  if (method !== "GET" && csrfToken) headers["X-CSRF-Token"] = csrfToken;

  let response: Response;
  try {
    response = await fetch(`${API}${path}`, {
      method,
      headers,
      body,
      credentials: "same-origin",
      signal: opts.signal,
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") throw err;
    throw new ApiError(0, "network", "network error");
  }

  const text = await response.text();
  let payload: unknown = null;
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch {
      payload = null;
    }
  }
  if (!response.ok) {
    const p = (payload ?? {}) as { error?: string; detail?: unknown; fields?: { field: string; message: string }[] };
    const detail = typeof p.detail === "string" ? p.detail : response.statusText || "request failed";
    const error = new ApiError(response.status, p.error ?? "error", detail, p.fields ?? []);
    if (response.status === 401 && !opts.quietUnauthorized) listeners.forEach((fn) => fn());
    throw error;
  }
  if (opts.schema) {
    const parsed = opts.schema.safeParse(payload);
    if (!parsed.success) {
      console.error("Unexpected API response", path, parsed.error.issues);
      throw new ApiError(response.status, "invalid_response", "The server sent a response this version of the app does not understand.");
    }
    return parsed.data;
  }
  return payload as T;
}

export const api = {
  get: <T>(path: string, opts?: Options<T>) => request<T>("GET", path, opts),
  post: <T>(path: string, body?: unknown, opts?: Options<T>) => request<T>("POST", path, { ...opts, body }),
  put: <T>(path: string, body?: unknown, opts?: Options<T>) => request<T>("PUT", path, { ...opts, body }),
  patch: <T>(path: string, body?: unknown, opts?: Options<T>) => request<T>("PATCH", path, { ...opts, body }),
  delete: <T>(path: string, opts?: Options<T>) => request<T>("DELETE", path, opts),
};

/** Fetch a server-rendered PNG and decode it (same-origin, so pixels are readable). */
export async function fetchBitmap(path: string, signal?: AbortSignal, exact = false): Promise<ImageBitmap> {
  if (isDemoMode()) return demoBitmap(path);
  const response = await fetch(`${API}${path}`, { credentials: "same-origin", signal });
  if (!response.ok) {
    if (response.status === 401) listeners.forEach((fn) => fn());
    throw new ApiError(response.status, "image", `Image request failed (${response.status}).`);
  }
  const blob = await response.blob();
  // Label and uncertainty values must arrive bit-exact: no colour management or premultiplication.
  return exact ? createImageBitmap(blob, { colorSpaceConversion: "none", premultiplyAlpha: "none" }) : createImageBitmap(blob);
}
