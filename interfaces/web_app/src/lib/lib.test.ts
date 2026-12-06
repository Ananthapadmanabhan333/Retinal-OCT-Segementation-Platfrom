import { afterEach, describe, expect, it, vi } from "vitest";
import { z } from "zod";
import { ApiError, onUnauthorized, request, setCsrfToken } from "./api";
import { formatPercent, humanAction, shortHash } from "./format";
import { applyBoundaryPoints, bandsFrom, boundaryMask, boundaryRows, boundaryStroke, colourAt, computePlaneMetrics, countDiff, moveBoundary, paintDisc, paintStroke, smoothBoundary } from "./labels";
import { detectFormat } from "./upload";

const MAPPING = { "0": "vitreous", "1": "ilm_opl", "2": "opl_isos", "3": "os", "4": "rpe", "5": "sub_rpe" };

describe("labels", () => {
  it("builds bands in order with colour-safe colours and background bands hidden", () => {
    const bands = bandsFrom(MAPPING);
    expect(bands.map((b) => b.band)).toEqual([0, 1, 2, 3, 4, 5]);
    expect(bands.filter((b) => !b.defaultVisible).map((b) => b.id)).toEqual(["vitreous", "sub_rpe"]);
    expect(new Set(bands.map((b) => b.colour)).size).toBe(6);
  });

  it("finds boundaries between different labels only", () => {
    const labels = new Uint8Array([1, 1, 2, 1, 1, 2, 3, 3, 3]);
    // A pixel is marked when its right or lower neighbour differs (each boundary drawn once).
    expect(Array.from(boundaryMask(labels, 3, 3))).toEqual([0, 1, 0, 1, 1, 1, 0, 0, 0]);
  });

  it("paints a disc and counts changed pixels", () => {
    const labels = new Uint8Array(25);
    expect(paintDisc(labels, 5, 5, 2, 2, 1, 4)).toBe(5);
    expect(labels[12]).toBe(4);
    expect(paintDisc(labels, 5, 5, 2, 2, 1, 4)).toBe(0);
  });

  it("strokes leave no gaps and stay inside the image", () => {
    const labels = new Uint8Array(100);
    paintStroke(labels, 10, 10, [0, 0], [9, 0], 1, 2);
    for (let x = 0; x < 10; x++) expect(labels[x]).toBe(2);
    expect(() => paintStroke(labels, 10, 10, [-5, -5], [20, 20], 3, 1)).not.toThrow();
    expect(countDiff(labels, new Uint8Array(100))).toBeGreaterThan(10);
  });

  it("maps uncertainty to the colour scale ends", () => {
    expect(colourAt("viridis", 0)).toBe("rgb(68, 1, 84)");
    expect(colourAt("viridis", 1)).toBe("rgb(253, 231, 37)");
    expect(colourAt("viridis", 7)).toBe(colourAt("viridis", 1));
  });
});

describe("upload format detection", () => {
  it("accepts single-file volume formats", () => {
    expect(detectFormat("scan.NII.GZ")).toEqual({ format: "nii.gz" });
    expect(detectFormat("a.nrrd")).toEqual({ format: "nrrd" });
  });
  it("refuses DICOM (identifiers) and detached headers with an explanation", () => {
    expect(detectFormat("IM0001.dcm")).toHaveProperty("error", expect.stringContaining("identifiers"));
    expect(detectFormat("vol.nhdr")).toHaveProperty("error", expect.stringContaining("two files"));
    expect(detectFormat("photo.jpg")).toHaveProperty("error", expect.stringContaining("Unsupported"));
  });
});

describe("api client", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    setCsrfToken(null);
  });

  it("sends the CSRF token on mutating requests only", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async () => new Response("{}", { status: 200 }));
    setCsrfToken("tok123");
    await request("POST", "/x", { body: { a: 1 } });
    await request("GET", "/y");
    const [, post] = fetchMock.mock.calls[0]!;
    const [, get] = fetchMock.mock.calls[1]!;
    expect((post!.headers as Record<string, string>)["X-CSRF-Token"]).toBe("tok123");
    expect((get!.headers as Record<string, string>)["X-CSRF-Token"]).toBeUndefined();
    expect(post!.credentials).toBe("same-origin");
  });

  it("normalises API errors with field details and plain-language messages", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ error: "invalid", detail: "size: must be > 0", fields: [{ field: "size", message: "must be > 0" }] }), { status: 422 }),
    );
    const err = (await request("POST", "/uploads").catch((e: unknown) => e)) as ApiError;
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(422);
    expect(err.fields[0]?.field).toBe("size");
    expect(new ApiError(0, "network", "x").userMessage).toMatch(/could not be reached/);
    expect(new ApiError(403, "forbidden", "permission required: user:manage").userMessage).toBe("Your role does not allow this action.");
  });

  it("signals 401 to listeners and rejects responses that fail validation", async () => {
    const spy = vi.fn();
    const off = onUnauthorized(spy);
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(new Response(JSON.stringify({ detail: "expired" }), { status: 401 }));
    await expect(request("GET", "/me")).rejects.toBeInstanceOf(ApiError);
    expect(spy).toHaveBeenCalledOnce();
    off();
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(new Response(JSON.stringify({ n: "not a number" }), { status: 200 }));
    await expect(request("GET", "/n", { schema: z.object({ n: z.number() }) })).rejects.toMatchObject({ code: "invalid_response" });
  });

  it("reports network failures as status 0", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("Failed to fetch"));
    await expect(request("GET", "/x")).rejects.toMatchObject({ status: 0 });
  });
});

describe("format", () => {
  it("formats values for people", () => {
    expect(shortHash("sha256:abcdef0123456789", 6)).toBe("abcdef");
    expect(humanAction("annotation.approved")).toBe("Annotation approved");
    expect(formatPercent(0.1234)).toBe("12.3%");
    expect(formatPercent(Number.NaN)).toBe("—");
  });
});

describe("boundary editing", () => {
  // Column of 10 rows: rows 0-2 band0 (1), 3-5 band1 (2), 6-9 band2 (3).
  const column = () => new Uint8Array([1, 1, 1, 2, 2, 2, 3, 3, 3, 3]);

  it("moves only the boundary between the two chosen bands", () => {
    const labels = column();
    expect(moveBoundary(labels, 1, 10, 0, 5, 0)).toBe(2); // band0/band1 boundary from row 3 to row 5
    expect(Array.from(labels)).toEqual([1, 1, 1, 1, 1, 2, 3, 3, 3, 3]);
    expect(moveBoundary(labels, 1, 10, 0, 1, 0)).toBe(4); // back up to row 1
    expect(Array.from(labels)).toEqual([1, 2, 2, 2, 2, 2, 3, 3, 3, 3]);
  });

  it("edits the column under the pointer, not the nearest one (review: round vs floor)", () => {
    const labels = column();
    // pointer at x = 0.6 lies in column 0 of a one-column image; rounding would pick column 1
    expect(moveBoundary(labels, 1, 10, 0.6, 5, 0)).toBe(2);
  });

  it("clamps to the two bands and never touches other layers or unlabelled pixels", () => {
    const labels = column();
    labels[4] = 0; // an unlabelled pixel inside band1
    moveBoundary(labels, 1, 10, 0, 9, 0); // asked to move beyond band1: stops at band1's bottom
    expect(Array.from(labels)).toEqual([1, 1, 1, 1, 0, 1, 3, 3, 3, 3]);
    expect(moveBoundary(column(), 1, 10, 0, 5, 3)).toBe(0); // bands 4/5 absent: nothing changes
  });

  it("interpolates across columns and matches boundaryRows", () => {
    const w = 5;
    const h = 10;
    const labels = new Uint8Array(w * h);
    for (let r = 0; r < h; r++) for (let x = 0; x < w; x++) labels[r * w + x] = r < 3 ? 1 : r < 6 ? 2 : 3;
    boundaryStroke(labels, w, h, [0, 2], [4, 6], 1); // band1/band2 boundary from row 2 (x=0) to row 6 (x=4)
    const rows = boundaryRows(labels, w, h, 3);
    expect(Array.from(rows[0]!)).toEqual([3, 3, 3, 3, 3]); // the other boundary is unchanged
    expect(Array.from(rows[1]!)).toEqual([3, 3, 4, 5, 6]); // rows 2,3,4,5,6 interpolated; row 2 clamped to 3
  });

  it("smooths jagged boundaries and applies control points cleanly", () => {
    const w = 5;
    const h = 10;
    const labels = new Uint8Array(w * h);
    for (let r = 0; r < h; r++) for (let x = 0; x < w; x++) labels[r * w + x] = r < 5 ? 1 : 2;
    moveBoundary(labels, w, h, 2, 2, 0); // spike at column 2
    expect(smoothBoundary(labels, w, h, 0, 2)).toBeGreaterThan(0);
    const applied = applyBoundaryPoints(labels, w, h, [[0, 3], [4, 7]], 0);
    expect(applied).toBeGreaterThan(0);
  });

  it("computes accurate per-band and foreground Dice & IoU between label planes", () => {
    const bands = bandsFrom(MAPPING);
    const a = new Uint8Array([2, 2, 3, 3]);
    const b = new Uint8Array([2, 2, 3, 2]);
    const m = computePlaneMetrics(a, b, bands);
    expect(m.changedPixels).toBe(1);
    expect(m.overallDice).toBeGreaterThan(0.7);
    expect(m.overallIoU).toBeGreaterThan(0.5);
  });
});
