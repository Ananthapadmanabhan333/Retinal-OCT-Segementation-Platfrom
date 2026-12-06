/**
 * Clearly isolated client-side Demo Preview adapter.
 *
 * Activated ONLY when the user explicitly signs in with the Demo Preview credentials
 * (`demo@dicnn.ai` / `DICNN-Demo-2026`) or clicks "Enter Demo Mode".
 * Never used for live backend sessions and explicitly labelled as illustrative sample data.
 */

export const DEMO_EMAIL = "demo@dicnn.ai";
export const DEMO_PASSWORD = "DICNN-Demo-2026";
const STORAGE_KEY = "dicnn.demo.active";

export function isDemoMode(): boolean {
  try {
    return typeof window !== "undefined" && window.sessionStorage.getItem(STORAGE_KEY) === "1";
  } catch {
    return false;
  }
}

export function setDemoMode(active: boolean): void {
  try {
    if (typeof window === "undefined") return;
    if (active) window.sessionStorage.setItem(STORAGE_KEY, "1");
    else window.sessionStorage.removeItem(STORAGE_KEY);
  } catch {
    // ignore storage errors
  }
}

export function isDemoCredentials(username: string, password: string): boolean {
  const u = username.trim().toLowerCase();
  return (u === DEMO_EMAIL || u === "demo" || u === "admin@dicnn.ai") && password === DEMO_PASSWORD;
}

// --- Synthetic OCT B-scan, Layer Label & Uncertainty Generators (for Demo Mode only) -------------
const W = 512;
const H = 256;
const N_BSCANS = 24;

function boundaryY(x: number, k: number, layerIdx: number): number {
  const nx = x / W;
  const nk = (k - N_BSCANS / 2) / (N_BSCANS / 2);
  const foveaDepth = Math.exp(-(nk * nk) * 2.2) * Math.exp(-(((nx - 0.5) / 0.13) ** 2));
  const tilt = Math.sin(nx * Math.PI * 1.4) * 8 + nk * 4;
  // 5 boundaries separating 6 bands (0=vitreous, 1=ilm_opl, 2=opl_isos, 3=os, 4=rpe, 5=sub_rpe)
  const bases = [84, 128, 158, 174, 192];
  const dips = [28, 16, 4, 2, 1];
  return Math.round(bases[layerIdx]! + tilt + dips[layerIdx]! * foveaDepth);
}

function makeOctBitmap(k: number): Promise<ImageBitmap> {
  const canvas = document.createElement("canvas");
  canvas.width = W;
  canvas.height = H;
  const ctx = canvas.getContext("2d")!;
  const img = ctx.createImageData(W, H);
  // Deterministic PRNG for realistic OCT speckle texture
  let seed = (k + 1) * 9301 + 49297;
  const rand = () => {
    seed = (seed * 16807) % 2147483647;
    return (seed - 1) / 2147483646;
  };
  for (let x = 0; x < W; x++) {
    const b0 = boundaryY(x, k, 0);
    const b1 = boundaryY(x, k, 1);
    const b2 = boundaryY(x, k, 2);
    const b3 = boundaryY(x, k, 3);
    const b4 = boundaryY(x, k, 4);
    for (let y = 0; y < H; y++) {
      let base = 14;
      if (y >= b0 && y < b1) base = 115 + Math.sin((y - b0) * 0.25) * 22;
      else if (y >= b1 && y < b2) base = 72 + (y - b1) * 0.6;
      else if (y >= b2 && y < b3) base = 188 - Math.abs(y - (b2 + b3) / 2) * 5;
      else if (y >= b3 && y < b4) base = 222 - Math.abs(y - (b3 + b4) / 2) * 4;
      else if (y >= b4) base = Math.max(18, 92 - (y - b4) * 1.15);
      // Speckle noise
      const speckle = (rand() - 0.5) * (y < b0 ? 18 : 54);
      const v = Math.max(0, Math.min(255, Math.round(base + speckle)));
      const o = (y * W + x) * 4;
      img.data[o] = v;
      img.data[o + 1] = v;
      img.data[o + 2] = v;
      img.data[o + 3] = 255;
    }
  }
  ctx.putImageData(img, 0, 0);
  return createImageBitmap(canvas);
}

const demoAnnotationOverrides = new Map<string, Map<number, Uint8Array>>();

function makeLabelsBitmap(k: number, isCorrected: boolean, annotationId?: string): Promise<ImageBitmap> {
  const canvas = document.createElement("canvas");
  canvas.width = W;
  canvas.height = H;
  const ctx = canvas.getContext("2d")!;
  const img = ctx.createImageData(W, H);
  const custom = annotationId ? demoAnnotationOverrides.get(annotationId)?.get(k) : undefined;
  if (custom && custom.length === W * H) {
    for (let i = 0; i < custom.length; i++) {
      const v = custom[i]!;
      const o = i * 4;
      img.data[o] = img.data[o + 1] = img.data[o + 2] = v;
      img.data[o + 3] = 255;
    }
  } else {
    for (let x = 0; x < W; x++) {
      // Small realistic correction bump near fovea on expert revision
      const delta = isCorrected ? Math.round(5 * Math.exp(-(((x - 295) / 36) ** 2))) : 0;
      const b0 = boundaryY(x, k, 0);
      const b1 = boundaryY(x, k, 1) - delta;
      const b2 = boundaryY(x, k, 2) + Math.round(delta * 0.6);
      const b3 = boundaryY(x, k, 3);
      const b4 = boundaryY(x, k, 4);
      for (let y = 0; y < H; y++) {
        // Pixel encoding: band + 1 (1..6)
        const code = y < b0 ? 1 : y < b1 ? 2 : y < b2 ? 3 : y < b3 ? 4 : y < b4 ? 5 : 6;
        const o = (y * W + x) * 4;
        img.data[o] = img.data[o + 1] = img.data[o + 2] = code;
        img.data[o + 3] = 255;
      }
    }
  }
  ctx.putImageData(img, 0, 0);
  return createImageBitmap(canvas, { colorSpaceConversion: "none", premultiplyAlpha: "none" });
}

function makeUncertaintyBitmap(k: number, kind: string): Promise<ImageBitmap> {
  const canvas = document.createElement("canvas");
  canvas.width = W;
  canvas.height = H;
  const ctx = canvas.getContext("2d")!;
  const img = ctx.createImageData(W, H);
  const scale = kind === "mutual_information" ? 0.8 : 1.0;
  for (let x = 0; x < W; x++) {
    const bs = [0, 1, 2, 3, 4].map((idx) => boundaryY(x, k, idx));
    const hotspot = Math.exp(-(((x - 295) / 42) ** 2)) * 0.55;
    for (let y = 0; y < H; y++) {
      let minDist = 999;
      for (const by of bs) {
        const d = Math.abs(y - by);
        if (d < minDist) minDist = d;
      }
      const edgeBand = Math.exp(-((minDist / 5.5) ** 2)) * (0.42 + hotspot);
      const val = Math.max(0, Math.min(255, Math.round(edgeBand * scale * 255)));
      const o = (y * W + x) * 4;
      img.data[o] = img.data[o + 1] = img.data[o + 2] = val;
      img.data[o + 3] = 255;
    }
  }
  ctx.putImageData(img, 0, 0);
  return createImageBitmap(canvas, { colorSpaceConversion: "none", premultiplyAlpha: "none" });
}

// --- Demo Fixtures matching exact Zod Schemas ---------------------------------------------------
const NOW = new Date().toISOString();
const hoursAgo = (h: number) => new Date(Date.now() - h * 3_600_000).toISOString();
const daysAgo = (d: number) => new Date(Date.now() - d * 86_400_000).toISOString();

const LABEL_MAPPING = { "0": "vitreous", "1": "ilm_opl", "2": "opl_isos", "3": "os", "4": "rpe", "5": "sub_rpe" };

const DEMO_ME = {
  user: {
    id: "usr-demo-01",
    username: "demo",
    display_name: "Dr. Demo Reviewer",
    email: DEMO_EMAIL,
    roles: ["admin", "reviewer", "annotator", "ml_engineer", "auditor"],
    mfa_enabled: true,
    must_change_password: false,
    last_login_at: NOW,
  },
  permissions: [
    "image:read",
    "image:upload",
    "prediction:create",
    "annotation:create",
    "annotation:review",
    "subject:assign",
    "dataset:read",
    "dataset:manage",
    "model:read",
    "model:manage",
    "model:approve",
    "job:read",
    "job:manage",
    "experiment:read",
    "learning:read",
    "learning:manage",
    "user:manage",
    "audit:read",
    "settings:manage",
  ],
  stage: "full",
  csrf_token: "demo-csrf-token",
  session_expires_at: new Date(Date.now() + 8 * 3_600_000).toISOString(),
  idle_timeout_minutes: 30,
  preferences: { overlay_opacity: 0.38, uncertainty_opacity: 0.65, colormap: "magma", show_outline: true },
  roles_catalog: {
    admin: { label: "Administrator", description: "System configuration, RBAC, and audit governance." },
    reviewer: { label: "Clinician", description: "Second-person review of expert annotations and challenger models." },
    annotator: { label: "Annotator", description: "Upload OCT scans, run AI segmentation, and edit boundaries." },
    ml_engineer: { label: "Researcher / ML", description: "Register datasets & models, launch training and learning jobs." },
    auditor: { label: "Auditor", description: "Read-only inspection and verification of the hash-chained audit trail." },
    viewer: { label: "Viewer", description: "Read-only inspection of OCT volumes and predictions." },
  },
};

const DEMO_IMAGES = [
  {
    image_id: "img-demo-oct-48291",
    blob: "sha256:9f84b2c7d4109a3e8b7120cc41a82e0991f48e1a2b3c4d5e",
    format: "nrrd",
    geometry: { size_xyz: [W, H, N_BSCANS], spacing_xyz: [0.0117, 0.00387, 0.12], origin_xyz: [0, 0, 0], direction: [1, 0, 0, 0, 1, 0, 0, 0, 1], calibration_verified: true },
    dtype: "uint8",
    shape: [N_BSCANS, H, W],
    case_label: "OCT-00048291-OD",
    dataset_id: "ds-oct5k-v1",
    created_at: hoursAgo(2),
    created_by: "dr.chen",
    subject_pseudonym: "SUBJ-01234",
    predictions: 2,
    annotations: 2,
  },
  {
    image_id: "img-demo-oct-48292",
    blob: "sha256:7c21a9e4f5812b6d9e0311aa90c74f1282d31b9c8a7e6f5d",
    format: "nrrd",
    geometry: { size_xyz: [W, H, N_BSCANS], spacing_xyz: [0.0117, 0.00387, 0.12], origin_xyz: [0, 0, 0], direction: [1, 0, 0, 0, 1, 0, 0, 0, 1], calibration_verified: true },
    dtype: "uint8",
    shape: [N_BSCANS, H, W],
    case_label: "OCT-00048292-OS",
    dataset_id: "ds-clinic-v1",
    created_at: hoursAgo(7),
    created_by: "dr.patel",
    subject_pseudonym: "SUBJ-01235",
    predictions: 1,
    annotations: 1,
  },
  {
    image_id: "img-demo-oct-48293",
    blob: "sha256:3a65d1e8c4092f7b1a8234ee52b91c4401e62a3d4f5b6c7e",
    format: "nii.gz",
    geometry: { size_xyz: [W, H, N_BSCANS], spacing_xyz: [0.0117, 0.00387, 0.12], origin_xyz: [0, 0, 0], direction: [1, 0, 0, 0, 1, 0, 0, 0, 1], calibration_verified: true },
    dtype: "uint8",
    shape: [N_BSCANS, H, W],
    case_label: "OCT-00048293-OD",
    dataset_id: "ds-oct5k-v1",
    created_at: daysAgo(1),
    created_by: "demo",
    subject_pseudonym: "SUBJ-01236",
    predictions: 1,
    annotations: 0,
  },
];

let demoAnnotations = [
  {
    annotation_id: "ann-demo-rev2",
    image_id: "img-demo-oct-48291",
    parent_prediction_id: "pred-demo-v230" as string | null,
    parent_annotation_id: null as string | null,
    author: "dr.lim",
    author_name: "Dr. Lin",
    note: "Refined OPL/IS-OS foveal boundary on central B-scans where MC entropy exceeded 0.35.",
    source: "web_editor",
    created_at: hoursAgo(1),
    summary: { labelled_fraction: 0.998, changed_pixels: 1842, edited_bscans: [10, 11, 12, 13] },
    status: "submitted",
    events: [
      { status: "draft", actor: "dr.lim", actor_name: "Dr. Lin", statement: "Initial boundary refinement", created_at: hoursAgo(1.5) },
      { status: "submitted", actor: "dr.lim", actor_name: "Dr. Lin", statement: "Ready for second-person review", created_at: hoursAgo(1) },
    ],
    governance_note: "Demo preview record — second-person approval enforces separation of duties.",
    case_label: "OCT-00048291-OD",
    can_review: true,
    root_prediction_id: "pred-demo-v230",
    model_version: "v2.3.0-attn-unet",
    revision: 2,
    quality: { version: "qc-v1", blocking: [], warnings: [] },
    boundaries_blob: "sha256:bd12a98812ef",
    subject_pseudonym: "SUBJ-01234",
    ground_truth: false,
  },
  {
    annotation_id: "ann-demo-rev1",
    image_id: "img-demo-oct-48292",
    parent_prediction_id: "pred-demo-v230-b" as string | null,
    parent_annotation_id: null as string | null,
    author: "dr.patel",
    author_name: "Dr. Patel",
    note: "Verified RPE and outer segment contour alignment.",
    source: "web_editor",
    created_at: hoursAgo(5),
    summary: { labelled_fraction: 0.999, changed_pixels: 924, edited_bscans: [11, 12] },
    status: "approved",
    events: [
      { status: "draft", actor: "dr.patel", actor_name: "Dr. Patel", statement: "Saved correction", created_at: hoursAgo(6) },
      { status: "submitted", actor: "dr.patel", actor_name: "Dr. Patel", statement: "Submitted", created_at: hoursAgo(5.5) },
      { status: "approved", actor: "demo", actor_name: "Dr. Demo Reviewer", statement: "All edited B-scans verified against intensity profile.", created_at: hoursAgo(5) },
    ],
    governance_note: "Approved in Demo Mode.",
    case_label: "OCT-00048292-OS",
    can_review: false,
    root_prediction_id: "pred-demo-v230-b",
    model_version: "v2.3.0-attn-unet",
    revision: 1,
    quality: { version: "qc-v1", blocking: [], warnings: [] },
    boundaries_blob: "sha256:cc91f88201aa",
    subject_pseudonym: "SUBJ-01235",
    ground_truth: true,
  },
];

const DEMO_MODELS = [
  {
    id: "mdl-v230",
    version: "v2.3.0-attn-unet",
    architecture: "Attention U-Net",
    weights_sha256: "sha256:81b2f94c0e7a23b109d4201f8a92c47e12d390ab45ef1234",
    manifest_path: "checkpoints/attn-unet-v230/best.json",
    run_name: "EXP-0234-attn-unet-replay",
    dataset_version: "OCT5k-v1.0",
    split_id: "patient-split-2026a",
    ontology_version: "oct-6band-v1",
    label_mapping: LABEL_MAPPING,
    metrics: { val_dice_fg: 0.9313, val_iou_fg: 0.8742, val_dice_c1: 0.946, val_dice_c2: 0.928, val_dice_c3: 0.912, val_dice_c4: 0.939 },
    epoch: 84,
    dropout: 0.2,
    research_only: true,
    status: "active",
    notes: "Demo champion model (illustrative sample metadata).",
    registered_at: daysAgo(12),
    registered_by: "mleng.demo",
    status_changed_at: daysAgo(10),
    predictions: 412,
    parent_model_id: "mdl-v220",
    method: "replay",
    simulated: false,
  },
  {
    id: "mdl-v240",
    version: "v2.4.0-attn-unet-rc1",
    architecture: "Attention U-Net",
    weights_sha256: "sha256:44e1a80d9b3c12f778e201aa93f56b8890c123de78ab5678",
    manifest_path: "checkpoints/attn-unet-v240-rc1/best.json",
    run_name: "EXP-0235-incremental-replay",
    dataset_version: "OCT5k-v1.0 + 48 curated",
    split_id: "patient-split-2026a",
    ontology_version: "oct-6band-v1",
    label_mapping: LABEL_MAPPING,
    metrics: { val_dice_fg: 0.9384, val_iou_fg: 0.8851 },
    epoch: 62,
    dropout: 0.2,
    research_only: true,
    status: "validated",
    notes: "Candidate trained with 20% experience replay; passed all non-regression gates.",
    registered_at: daysAgo(2),
    registered_by: "mleng.demo",
    status_changed_at: daysAgo(1),
    predictions: 0,
    parent_model_id: "mdl-v230",
    method: "replay",
    simulated: false,
  },
  {
    id: "mdl-v220",
    version: "v2.2.0-unet-baseline",
    architecture: "MONAI U-Net",
    weights_sha256: "sha256:19a4c77e2d1b90f332c810bb72a45d9912e345fa89bc9012",
    manifest_path: "checkpoints/monai-unet-v220/best.json",
    run_name: "EXP-0232-unet-baseline",
    dataset_version: "OCT5k-v1.0",
    split_id: "patient-split-2026a",
    ontology_version: "oct-6band-v1",
    label_mapping: LABEL_MAPPING,
    metrics: { val_dice_fg: 0.9218, val_iou_fg: 0.8584 },
    epoch: 76,
    dropout: 0.2,
    research_only: true,
    status: "superseded",
    notes: "Previous champion retained for instant rollback.",
    registered_at: daysAgo(28),
    registered_by: "mleng.demo",
    status_changed_at: daysAgo(10),
    predictions: 690,
    parent_model_id: null,
    method: "base",
    simulated: false,
  },
];

const DEMO_DATASETS = [
  {
    id: "ds-oct5k-v1",
    version: "OCT5k-v1.0",
    name: "OCT5k Curated Retinal Layers",
    index_path: "data/processed/oct5k_v1/index.json",
    index_sha256: "sha256:a1b2c3d4e5f60718293a4b5c6d7e8f90123456789abcdef0",
    summary: {
      n_bscans: 5016,
      n_volumes: 128,
      n_subjects: 92,
      n_annotations: 5016,
      n_annotations_excluded: 14,
      diagnosis_groups: { Normal: 2140, AMD: 1520, DME: 1356 },
      devices: ["Heidelberg Spectralis"],
      ontology_version: "oct-6band-v1",
      sources: [{ source_id: "OCT5k-public", licence: "CC-BY-NC-4.0", commercial_use: "not granted" }],
      splits: [{ split_id: "patient-split-2026a", counts: { train: { subjects: 64, bscans: 3510 }, val: { subjects: 14, bscans: 752 }, test_locked: { subjects: 14, bscans: 754 } } }],
    },
    research_only: true,
    status: "active",
    notes: "Primary research training & validation benchmark (patient-level stratified splits).",
    registered_at: daysAgo(35),
    registered_by: "mleng.demo",
    integrity: "verified",
  },
  {
    id: "ds-clinic-v1",
    version: "DeID-Research-v1.2",
    name: "De-Identified Multi-Scan Cohort",
    index_path: "data/processed/deid_v12/index.json",
    index_sha256: "sha256:f0e1d2c3b4a5968778695a4b3c2d1e0fa9b8c7d6e5f43210",
    summary: {
      n_bscans: 2048,
      n_volumes: 64,
      n_subjects: 48,
      n_annotations: 1920,
      n_annotations_excluded: 8,
      diagnosis_groups: { Normal: 880, DME: 640, DR: 528 },
      devices: ["Heidelberg Spectralis", "Zeiss Cirrus"],
      ontology_version: "oct-6band-v1",
      sources: [{ source_id: "IRB-Study-2026", licence: "Institutional Research Agreement", commercial_use: "not granted" }],
      splits: [{ split_id: "cohort-split-v1", counts: { train: { subjects: 34 }, val: { subjects: 7 }, holdout: { subjects: 7 } } }],
    },
    research_only: true,
    status: "active",
    notes: "De-identified research cohort used for continual learning evaluation.",
    registered_at: daysAgo(14),
    registered_by: "dr.chen",
    integrity: "verified",
  },
  {
    id: "ds-ext-val",
    version: "External-Gate-v1.0",
    name: "Locked Gate Evaluation Set",
    index_path: "data/processed/gate_v1/index.json",
    index_sha256: "sha256:55aa66bb77cc88dd99ee00ff112233445566778899aabbcc",
    summary: {
      n_bscans: 456,
      n_volumes: 19,
      n_subjects: 19,
      n_annotations: 456,
      n_annotations_excluded: 0,
      diagnosis_groups: { Normal: 192, AMD: 144, DME: 120 },
      devices: ["Heidelberg Spectralis"],
      ontology_version: "oct-6band-v1",
      sources: [{ source_id: "Locked-Gate-Cohort", licence: "Research Only", commercial_use: "not granted" }],
      splits: [{ split_id: "gate-locked", counts: { gate: { subjects: 19, bscans: 456 } } }],
    },
    research_only: true,
    status: "locked",
    notes: "Frozen non-regression gate benchmark for champion–challenger comparison.",
    registered_at: daysAgo(30),
    registered_by: "admin",
    integrity: "verified",
  },
];

const DEMO_HISTORY = Array.from({ length: 20 }, (_, i) => {
  const epoch = (i + 1) * 4;
  const t = i / 19;
  return {
    epoch,
    val_dice_fg: Number((0.76 + 0.172 * (1 - Math.exp(-3.2 * t))).toFixed(4)),
    val_iou_fg: Number((0.64 + 0.236 * (1 - Math.exp(-3.0 * t))).toFixed(4)),
    train_loss: Number((0.62 * Math.exp(-2.4 * t) + 0.08).toFixed(4)),
    val_loss: Number((0.66 * Math.exp(-2.1 * t) + 0.11).toFixed(4)),
  };
});

const DEMO_EXPERIMENTS = [
  {
    run: "EXP-0235-incremental-replay",
    name: "EXP-0235 (Attention U-Net Replay)",
    description: "Experience-replay incremental run from champion v2.3.0 with 48 expert corrections.",
    architecture: "Attention U-Net",
    seed: 20261121,
    max_epochs: 80,
    dataset_version: "OCT5k-v1.0",
    split_id: "patient-split-2026a",
    experiment: "continual-replay",
    epochs_run: 80,
    best_epoch: 62,
    best_metrics: { val_dice_fg: 0.9384, val_iou_fg: 0.8851 },
    last: { val_dice_fg: 0.9369, val_loss: 0.112 },
    state: "complete",
    has_report: true,
    modified: hoursAgo(3),
  },
  {
    run: "EXP-0234-attn-unet-replay",
    name: "EXP-0234 (Attention U-Net Champion)",
    description: "Attention U-Net baseline trained on patient-stratified OCT5k-v1.0.",
    architecture: "Attention U-Net",
    seed: 20261121,
    max_epochs: 100,
    dataset_version: "OCT5k-v1.0",
    split_id: "patient-split-2026a",
    experiment: "architecture-comparison",
    epochs_run: 100,
    best_epoch: 84,
    best_metrics: { val_dice_fg: 0.9313, val_iou_fg: 0.8742 },
    last: { val_dice_fg: 0.9301, val_loss: 0.118 },
    state: "complete",
    has_report: true,
    modified: daysAgo(12),
  },
  {
    run: "EXP-0232-unet-baseline",
    name: "EXP-0232 (MONAI U-Net Baseline)",
    description: "MONAI U-Net reference architecture across 6 retinal bands.",
    architecture: "MONAI U-Net",
    seed: 20261122,
    max_epochs: 100,
    dataset_version: "OCT5k-v1.0",
    split_id: "patient-split-2026a",
    experiment: "architecture-comparison",
    epochs_run: 100,
    best_epoch: 76,
    best_metrics: { val_dice_fg: 0.9218, val_iou_fg: 0.8584 },
    last: { val_dice_fg: 0.9204, val_loss: 0.129 },
    state: "complete",
    has_report: true,
    modified: daysAgo(28),
  },
];

const DEMO_JOBS = [
  {
    id: "job-demo-learn-01",
    kind: "learn",
    params: { method: "replay", champion_version: "v2.3.0-attn-unet", entry_ids: ["lq-1", "lq-2", "lq-3"] },
    status: "running",
    progress: 0.64,
    message: "Epoch 51 / 80 — Val Dice 0.9371 (replay ratio 20%)",
    created_at: hoursAgo(1.2),
    created_by: "mleng.demo",
    started_at: hoursAgo(1.1),
    finished_at: null,
    exit_code: null,
    result: {},
    cancel_requested: false,
    worker: "gpu-worker-01",
  },
  {
    id: "job-demo-gates-02",
    kind: "gates",
    params: { model_version: "v2.4.0-attn-unet-rc1", champion_version: "v2.3.0-attn-unet" },
    status: "succeeded",
    progress: 1,
    message: "All 6 validation gates passed against champion v2.3.0-attn-unet",
    created_at: daysAgo(1),
    created_by: "mleng.demo",
    started_at: daysAgo(1),
    finished_at: daysAgo(1),
    exit_code: 0,
    result: { report: "reports/continual_learning/gates-v240.md" },
    cancel_requested: false,
    worker: "gpu-worker-01",
  },
];

const DEMO_USERS = [
  { id: "usr-demo-01", username: "demo", display_name: "Dr. Demo Reviewer", email: DEMO_EMAIL, roles: ["admin", "reviewer", "annotator", "ml_engineer", "auditor"], is_active: true, mfa_enabled: true, must_change_password: false, locked_until: null, created_at: daysAgo(40), last_login_at: NOW, password_changed_at: daysAgo(10), active_sessions: 1 },
  { id: "usr-demo-02", username: "dr.chen", display_name: "Dr. Alex Chen", email: "a.chen@research-eye.org", roles: ["reviewer"], is_active: true, mfa_enabled: true, must_change_password: false, locked_until: null, created_at: daysAgo(35), last_login_at: hoursAgo(2), password_changed_at: daysAgo(20), active_sessions: 1 },
  { id: "usr-demo-03", username: "dr.lim", display_name: "Dr. Maya Lin", email: "m.lin@research-eye.org", roles: ["annotator"], is_active: true, mfa_enabled: true, must_change_password: false, locked_until: null, created_at: daysAgo(30), last_login_at: hoursAgo(1), password_changed_at: daysAgo(25), active_sessions: 2 },
  { id: "usr-demo-04", username: "mleng.demo", display_name: "Jordan Patel", email: "j.patel@research-eye.org", roles: ["ml_engineer"], is_active: true, mfa_enabled: true, must_change_password: false, locked_until: null, created_at: daysAgo(38), last_login_at: hoursAgo(3), password_changed_at: daysAgo(15), active_sessions: 1 },
  { id: "usr-demo-05", username: "auditor.demo", display_name: "Samira Nair", email: "s.nair@research-eye.org", roles: ["auditor"], is_active: true, mfa_enabled: false, must_change_password: false, locked_until: null, created_at: daysAgo(22), last_login_at: daysAgo(2), password_changed_at: daysAgo(22), active_sessions: 0 },
];

const DEMO_AUDIT = [
  { seq: 1048, ts: hoursAgo(0.4), actor_id: "usr-demo-03", actor: "dr.lim", action: "annotation.submitted", object_type: "annotation", object_id: "ann-demo-rev2", details: { image_id: "img-demo-oct-48291", edited_bscans: [10, 11, 12, 13] }, ip: "10.24.0.14", hash: "sha256:88a1c3f492e17b09d44f91a2", prev_hash: "sha256:41f0b8c273a19d55e10b82c3" },
  { seq: 1047, ts: hoursAgo(1.2), actor_id: "usr-demo-04", actor: "mleng.demo", action: "job.queued", object_type: "job", object_id: "job-demo-learn-01", details: { kind: "learn", method: "replay" }, ip: "10.24.0.21", hash: "sha256:41f0b8c273a19d55e10b82c3", prev_hash: "sha256:9c2e77a180d34f11a92c67d1" },
  { seq: 1046, ts: hoursAgo(5), actor_id: "usr-demo-01", actor: "demo", action: "annotation.approved", object_type: "annotation", object_id: "ann-demo-rev1", details: { image_id: "img-demo-oct-48292", ground_truth: true }, ip: "10.24.0.11", hash: "sha256:9c2e77a180d34f11a92c67d1", prev_hash: "sha256:3d1a55e019b72c88f41d23a9" },
  { seq: 1045, ts: daysAgo(1), actor_id: "usr-demo-04", actor: "mleng.demo", action: "model.gates_passed", object_type: "model", object_id: "mdl-v240", details: { version: "v2.4.0-attn-unet-rc1", gates_passed: 6 }, ip: "10.24.0.21", hash: "sha256:3d1a55e019b72c88f41d23a9", prev_hash: "sha256:7b4e12f908c13a66d29e44b0" },
  { seq: 1044, ts: daysAgo(10), actor_id: "usr-demo-02", actor: "dr.chen", action: "model.activated", object_type: "model", object_id: "mdl-v230", details: { version: "v2.3.0-attn-unet", previous: "v2.2.0-unet-baseline" }, ip: "10.24.0.18", hash: "sha256:7b4e12f908c13a66d29e44b0", prev_hash: "sha256:000000000000000000000000" },
];

// --- Request & Bitmap Routers for Demo Mode ------------------------------------------------------
export async function demoBitmap(path: string): Promise<ImageBitmap> {
  const bscanMatch = /\/bscans\/(\d+)/.exec(path);
  const k = bscanMatch ? Number(bscanMatch[1]) : 12;
  if (path.includes("/uncertainty.png")) {
    const kind = path.includes("mutual_information") ? "mutual_information" : "entropy";
    return makeUncertaintyBitmap(k, kind);
  }
  if (path.includes("/labels.png")) {
    const annMatch = /^\/annotations\/([^/]+)\//.exec(path);
    return makeLabelsBitmap(k, !!annMatch, annMatch?.[1]);
  }
  return makeOctBitmap(k);
}

export async function demoRequest(method: string, path: string, body?: unknown): Promise<unknown> {
  const [cleanPath, queryStr = ""] = path.split("?");
  const params = new URLSearchParams(queryStr);

  if (cleanPath === "/auth/login" && method === "POST") {
    const b = (body ?? {}) as { username?: string; password?: string };
    if (isDemoCredentials(b.username ?? "", b.password ?? "")) {
      setDemoMode(true);
      return { stage: "full", csrf_token: "demo-csrf-token", user: DEMO_ME.user };
    }
    throw new Error("INVALID_DEMO_CREDENTIALS");
  }
  if (cleanPath === "/auth/logout") {
    setDemoMode(false);
    return { ok: true };
  }
  if (cleanPath === "/auth/me") return DEMO_ME;
  if (cleanPath === "/me/preferences") {
    if (method === "PUT" && body && typeof body === "object" && "prefs" in body) {
      Object.assign(DEMO_ME.preferences, (body as { prefs: Record<string, unknown> }).prefs);
    }
    return DEMO_ME.preferences;
  }
  if (cleanPath === "/dashboard") {
    return {
      counts: {
        images: DEMO_IMAGES.length,
        predictions_24h: 18,
        awaiting_review: demoAnnotations.filter((a) => a.status === "submitted").length,
        approved: demoAnnotations.filter((a) => a.status === "approved").length,
        my_drafts: demoAnnotations.filter((a) => a.status === "draft").length,
        jobs_running: 1,
        jobs_queued: 0,
        audit_records: DEMO_AUDIT.length,
      },
      active_model: {
        id: DEMO_MODELS[0]!.id,
        version: DEMO_MODELS[0]!.version,
        architecture: DEMO_MODELS[0]!.architecture,
        dataset_version: DEMO_MODELS[0]!.dataset_version,
        metrics: DEMO_MODELS[0]!.metrics,
        status_changed_at: DEMO_MODELS[0]!.status_changed_at,
        research_only: true,
      },
      recent_images: DEMO_IMAGES.map((i) => ({ image_id: i.image_id, case_label: i.case_label, created_at: i.created_at, shape: i.shape })),
      activity: DEMO_AUDIT.map((a) => ({ seq: a.seq, ts: a.ts, actor: a.actor, action: a.action, object_type: a.object_type, object_id: a.object_id })),
    };
  }
  if (cleanPath === "/images" && method === "GET") {
    const q = (params.get("q") ?? "").toLowerCase();
    const items = q ? DEMO_IMAGES.filter((i) => i.case_label.toLowerCase().includes(q) || i.image_id.includes(q)) : DEMO_IMAGES;
    return { items, total: items.length, limit: 25, offset: 0 };
  }
  if (cleanPath?.startsWith("/images/") && cleanPath.endsWith("/annotations") && method === "GET") {
    const imageId = cleanPath.split("/")[2];
    return demoAnnotations.filter((a) => a.image_id === imageId);
  }
  if (cleanPath?.startsWith("/images/") && cleanPath.endsWith("/annotations/edits") && method === "POST") {
    const imageId = cleanPath.split("/")[2]!;
    const b = (body ?? {}) as { note?: string; edits?: { bscan: number }[]; parent_prediction_id?: string; parent_annotation_id?: string };
    const newId = `ann-demo-${Date.now().toString(36)}`;
    const created = {
      ...demoAnnotations[0]!,
      annotation_id: newId,
      image_id: imageId,
      parent_prediction_id: b.parent_prediction_id ?? "pred-demo-v230",
      parent_annotation_id: b.parent_annotation_id ?? null,
      author: DEMO_ME.user.username,
      author_name: DEMO_ME.user.display_name,
      note: b.note || "Demo interactive edit",
      created_at: new Date().toISOString(),
      summary: { labelled_fraction: 0.998, changed_pixels: (b.edits?.length ?? 1) * 320, edited_bscans: (b.edits ?? []).map((e) => e.bscan) },
      status: "draft",
      events: [{ status: "draft", actor: DEMO_ME.user.username, actor_name: DEMO_ME.user.display_name, statement: "Saved in Demo Mode", created_at: new Date().toISOString() }],
      revision: demoAnnotations.length + 1,
      ground_truth: false,
    };
    demoAnnotations = [...demoAnnotations, created];
    return created;
  }
  if (cleanPath?.startsWith("/images/") && cleanPath.endsWith("/predictions") && method === "POST") {
    const imageId = cleanPath.split("/")[2]!;
    return buildDemoPrediction("pred-demo-v230", imageId);
  }
  if (cleanPath?.startsWith("/images/") && cleanPath.endsWith("/subject") && method === "PUT") {
    const imageId = cleanPath.split("/")[2]!;
    const img = DEMO_IMAGES.find((i) => i.image_id === imageId);
    if (img && body && typeof body === "object" && "pseudonym" in body) {
      img.subject_pseudonym = String((body as { pseudonym: string }).pseudonym);
    }
    return { ok: true };
  }
  if (cleanPath?.startsWith("/images/") && cleanPath.split("/").length === 3) {
    const imageId = cleanPath.split("/")[2]!;
    const img = DEMO_IMAGES.find((i) => i.image_id === imageId) ?? DEMO_IMAGES[0]!;
    const anns = demoAnnotations.filter((a) => a.image_id === img.image_id);
    return {
      ...img,
      predictions: [{ prediction_id: "pred-demo-v230", model_version: "v2.3.0-attn-unet", n_samples: 10, created_at: hoursAgo(2) }],
      annotations: anns.map((a) => ({
        annotation_id: a.annotation_id,
        status: a.status,
        created_at: a.created_at,
        parent_prediction_id: a.parent_prediction_id,
        parent_annotation_id: a.parent_annotation_id,
      })),
    };
  }
  if (cleanPath?.startsWith("/predictions/") && cleanPath.endsWith("/review-regions")) {
    const pid = cleanPath.split("/")[2]!;
    return {
      prediction_id: pid,
      uncertainty_kind: params.get("kind") ?? "entropy",
      anatomical_findings: [
        { kind: "fragmented_band", bscan: 12, x0: 272, x1: 318, columns: 46 },
        { kind: "layer_order", bscan: 11, x0: 280, x1: 310, columns: 30 },
      ],
      anatomical_findings_total: 2,
      uncertainty_ranking: [
        { bscan: 12, x0: 268, x1: 320, y0: 112, y1: 178, score: 0.418 },
        { bscan: 11, x0: 274, x1: 326, y0: 116, y1: 176, score: 0.376 },
        { bscan: 13, x0: 260, x1: 312, y0: 118, y1: 180, score: 0.342 },
        { bscan: 10, x0: 256, x1: 308, y0: 120, y1: 174, score: 0.289 },
      ],
      segments_ranked: 384,
      segment_width_px: 52,
      note: "Illustrative demo regions ranked by synthetic entropy.",
    };
  }
  if (cleanPath?.startsWith("/predictions/") && cleanPath.split("/").length === 3) {
    return buildDemoPrediction(cleanPath.split("/")[2]!, DEMO_IMAGES[0]!.image_id);
  }
  if (cleanPath?.startsWith("/annotations/") && cleanPath.endsWith("/comparison")) {
    const aid = cleanPath.split("/")[2]!;
    return {
      annotation_id: aid,
      against: { kind: "prediction", id: "pred-demo-v230" },
      changed_pixels: 1842,
      changed_fraction: 0.0059,
      per_bscan_changed: { "10": 310, "11": 488, "12": 642, "13": 402 },
      dice_per_band: { "0": 0.9991, "1": 0.9712, "2": 0.9648, "3": 0.9824, "4": 0.9918, "5": 0.9994 },
      boundary_shift: [
        { boundary: 0, mean_px: 0.12, max_px: 1, columns_moved: 14 },
        { boundary: 1, mean_px: 2.34, max_px: 5, columns_moved: 96 },
        { boundary: 2, mean_px: 1.48, max_px: 3, columns_moved: 72 },
        { boundary: 3, mean_px: 0.28, max_px: 1, columns_moved: 22 },
        { boundary: 4, mean_px: 0.11, max_px: 1, columns_moved: 9 },
      ],
    };
  }
  if (cleanPath?.startsWith("/annotations/") && cleanPath.endsWith("/history")) {
    const aid = cleanPath.split("/")[2]!;
    return {
      annotation_id: aid,
      original_prediction: { prediction_id: "pred-demo-v230", model_version: "v2.3.0-attn-unet", created_at: hoursAgo(2), n_samples: 10, labels_blob: "sha256:demo" },
      revisions: demoAnnotations.map((a) => ({ ...a, is_selected: a.annotation_id === aid })),
      later_revisions: [],
      ground_truth_annotation_id: "ann-demo-rev1",
      ground_truth_rule: "Most recently approved revision becomes active ground truth.",
    };
  }
  if (cleanPath?.startsWith("/annotations/") && /\/(submit|approve|reject)$/.test(cleanPath) && method === "POST") {
    const parts = cleanPath.split("/");
    const aid = parts[2]!;
    const act = parts[3] as "submit" | "approve" | "reject";
    const statusMap = { submit: "submitted", approve: "approved", reject: "rejected" } as const;
    const found = demoAnnotations.find((a) => a.annotation_id === aid) ?? demoAnnotations[0]!;
    found.status = statusMap[act];
    if (act === "approve") found.ground_truth = true;
    return found;
  }
  if (cleanPath === "/reviews") {
    const status = params.get("status") ?? "submitted";
    return demoAnnotations.filter((a) => a.status === status);
  }
  if (cleanPath === "/datasets") return DEMO_DATASETS;
  if (cleanPath === "/datasets/candidates") return [];
  if (cleanPath?.startsWith("/datasets/")) {
    const id = cleanPath.split("/")[2];
    return DEMO_DATASETS.find((d) => d.id === id) ?? DEMO_DATASETS[0]!;
  }
  if (cleanPath === "/models") return DEMO_MODELS;
  if (cleanPath === "/models/candidates") return [];
  if (cleanPath?.startsWith("/models/") && cleanPath.endsWith("/lifecycle")) {
    const id = cleanPath.split("/")[2];
    const m = DEMO_MODELS.find((x) => x.id === id) ?? DEMO_MODELS[0]!;
    const champ = DEMO_MODELS[0]!;
    return {
      model: m,
      lineage: {
        method: m.method ?? "replay",
        initialised_from: champ.version,
        correction_set: "curated-batch-2026-12",
        queue_entries_train: ["lq-1", "lq-2", "lq-3", "lq-4"],
        queue_entries_holdout: ["lq-5"],
        replay: { buffer_size: 256, ratio: 0.2 },
        recipe: { learning_rate: "1e-4", max_epochs: 80 },
        job_id: "job-demo-learn-01",
      },
      parent: m.parent_model_id ? DEMO_MODELS.find((x) => x.id === m.parent_model_id) ?? null : null,
      champion: champ,
      is_champion: m.id === champ.id,
      events: [
        { seq: 1, event: "registered", status: "registered", actor: "mleng.demo", statement: "Registered from EXP-0235", details: {}, at: m.registered_at },
        { seq: 2, event: "gates_passed", status: "validated", actor: "gpu-worker-01", statement: "6/6 validation gates passed", details: {}, at: m.status_changed_at ?? m.registered_at },
      ],
      gate_reports: [],
      latest_against_champion:
        m.id === champ.id
          ? null
          : {
              id: "gate-demo-01",
              model_id: m.id,
              champion_id: champ.id,
              job_id: "job-demo-gates-02",
              passed: true,
              policy_version: "policy-v1",
              policy_status: "provisional",
              policy_hash: "sha256:policy1234",
              gate_set_uses: 2,
              created_at: daysAgo(1),
              gates: [
                { key: "non_inferiority", title: "Gate-Set Non-Inferiority", passed: true, evaluable: true, detail: "Δ Dice +0.0071 (threshold ≥ -0.005)" },
                { key: "forgetting", title: "Catastrophic Forgetting Check", passed: true, evaluable: true, detail: "Max per-layer drop -0.0012 (within -0.010 bound)" },
                { key: "calibration", title: "Uncertainty Calibration (ECE)", passed: true, evaluable: true, detail: "ECE 0.021 vs Champion 0.024" },
                { key: "holdout", title: "Expert Correction Holdout Gain", passed: true, evaluable: true, detail: "Holdout Dice improved from 0.919 to 0.941" },
              ],
              summary: {
                gate_set: { champion: { n_images: 19, dice_fg: 0.9313, ece: 0.024 }, challenger: { n_images: 19, dice_fg: 0.9384, ece: 0.021 } },
                holdout: { champion: { n_images: 7, dice_fg: 0.919, ece: 0.029 }, challenger: { n_images: 7, dice_fg: 0.941, ece: 0.022 } },
              },
              policy_note: "Illustrative demo gate thresholds (research policy).",
            },
      approval_blockers: [],
      was_active: m.status === "active" || m.status === "superseded",
      requested_by: "mleng.demo",
    };
  }
  if (cleanPath === "/jobs") return DEMO_JOBS;
  if (cleanPath === "/jobs/configs") {
    return [
      { path: "configs/oct5k_attn_unet.yaml", valid: true, name: "Attention U-Net", architecture: "attention_unet", epochs: 100, dataset_version: "OCT5k-v1.0" },
      { path: "configs/oct5k_unet_baseline.yaml", valid: true, name: "MONAI U-Net", architecture: "unet", epochs: 100, dataset_version: "OCT5k-v1.0" },
    ];
  }
  if (cleanPath?.startsWith("/jobs/") && cleanPath.endsWith("/log")) {
    return {
      lines: [
        "[2026-12-06 15:10:02] Starting incremental learning job (method=replay, ratio=0.20)",
        "[2026-12-06 15:10:04] Loaded champion weights v2.3.0-attn-unet (SHA-256 verified)",
        "[2026-12-06 15:12:41] Epoch 20/80 — train_loss=0.1482 val_loss=0.1320 val_dice_fg=0.9294",
        "[2026-12-06 15:16:19] Epoch 40/80 — train_loss=0.1124 val_loss=0.1185 val_dice_fg=0.9352",
        "[2026-12-06 15:19:08] Epoch 51/80 — train_loss=0.0987 val_loss=0.1131 val_dice_fg=0.9371 (new best)",
      ],
      truncated: false,
    };
  }
  if (cleanPath === "/experiments") return DEMO_EXPERIMENTS;
  if (cleanPath?.startsWith("/experiments/")) {
    const run = decodeURIComponent(cleanPath.split("/")[2] ?? "");
    const exp = DEMO_EXPERIMENTS.find((e) => e.run === run) ?? DEMO_EXPERIMENTS[0]!;
    return { ...exp, config: { optimizer: "AdamW", lr: 0.0003, batch_size: 8 }, history: DEMO_HISTORY };
  }
  if (cleanPath === "/reports") {
    return [{ id: "EXP-0235-incremental-replay", kind: "run", modified: hoursAgo(3) }];
  }
  if (cleanPath === "/reports/view") {
    return {
      path: "reports/demo.md",
      markdown: "# Demo Experiment Summary\n\n> **Demo Mode**: Illustrative sample report.\n\n- Best Validation Dice (FG): `0.9384`\n- Best Validation IoU (FG): `0.8851`\n- Replay buffer ratio: `20%`",
    };
  }
  if (cleanPath === "/learning-queue") {
    return {
      items: [
        {
          id: "lq-demo-1",
          annotation_id: "ann-demo-rev1",
          image_id: "img-demo-oct-48292",
          case_label: "OCT-00048292-OS",
          eligible: true,
          reasons: [],
          provenance: { subject_pseudonym: "SUBJ-01235", model_version: "v2.3.0-attn-unet", revision: 1, dataset_version: "DeID-Research-v1.2", labels_blob: "sha256:cc91f882" },
          criteria_version: "learning-v1",
          created_at: hoursAgo(5),
          status: "queued",
          author: "dr.patel",
          annotation_status: "approved",
          events: [{ status: "queued", actor: "system", reason: "Meets all eligibility gates", at: hoursAgo(5) }],
        },
      ],
      counts: { queued: 1, ineligible: 0, superseded: 0, withdrawn: 0 },
      criteria: [
        "Annotation approved by a second-person clinician reviewer.",
        "De-identified patient pseudonym recorded for subject-level split isolation.",
        "Anatomical QC checks passed or explicitly acknowledged.",
        "Source dataset provenance & research-use status verified.",
      ],
    };
  }
  if (cleanPath === "/learning-queue/manifest") {
    return { generated_at: NOW, mode: "demo", entries: 1 };
  }
  if (cleanPath === "/users") return DEMO_USERS;
  if (cleanPath === "/audit") return { items: DEMO_AUDIT, next_before_seq: null };
  if (cleanPath === "/audit/verify") {
    return { valid: true, records: DEMO_AUDIT.length, head: DEMO_AUDIT[0]!.hash, verified_at: NOW };
  }
  if (cleanPath === "/auth/tokens") {
    return [
      { id: "tok-demo-1", name: "3D Slicer Workstation", prefix: "rls_demo8a", created_at: daysAgo(15), expires_at: daysAgo(-75), last_used_at: hoursAgo(4), revoked_at: null },
    ];
  }
  if (cleanPath === "/settings/system") {
    return {
      values: { "inference.default_mc_samples": 10, "inference.max_mc_samples": 50, "uploads.max_size_mib": 512, "security.require_mfa_for_admins": true },
      defaults: { "inference.default_mc_samples": 10, "inference.max_mc_samples": 50, "uploads.max_size_mib": 512, "security.require_mfa_for_admins": true },
      editable: true,
      server: { session_idle_minutes: 30, session_absolute_hours: 12, max_failed_logins: 5, lockout_minutes: 15, device: "cuda:0 (Demo Preview)" },
    };
  }
  if (cleanPath === "/system/compute") {
    return {
      gpu: { available: true, name: "NVIDIA RTX 4060 (Demo Telemetry)", utilization_pct: 42, memory_used_mib: 3120, memory_total_mib: 8192, processes: [{ pid: "4821", name: "rls-worker", memory: "2940 MiB" }] },
      worker: { state: "running_job", age_seconds: 3, alive: true, job_id: "job-demo-learn-01" },
    };
  }
  if (cleanPath === "/system/operations") {
    return {
      api_version: "0.1.0-demo",
      champion: { id: "mdl-v230", version: "v2.3.0-attn-unet", since: daysAgo(10), deployable: true, reason: null, legacy: false },
      models: { active: 1, validated: 1, superseded: 1 },
      jobs: { running: 1, succeeded: 1 },
      worker: { worker: "gpu-worker-01", state: "running_job", job_id: "job-demo-learn-01", ts: NOW },
      errors: [],
      last_backup: { at: hoursAgo(6), name: "rls-backup-demo" },
      database_revision: "0004_error_events",
      encryption_at_rest: true,
      tls: true,
      inference: { mode: "service", health: { status: "ok" } },
      gpu: { available: true, name: "NVIDIA RTX 4060 (Demo)", utilization_pct: 42, memory_used_mib: 3120, memory_total_mib: 8192 },
    };
  }
  return { ok: true };
}

function buildDemoPrediction(pid: string, imageId: string) {
  const per_bscan = Array.from({ length: N_BSCANS }, (_, j) => {
    const dist = Math.abs(j - N_BSCANS / 2) / (N_BSCANS / 2);
    const mean = Number((0.06 + 0.14 * Math.exp(-dist * dist * 2.5)).toFixed(4));
    return { bscan: j, retina_mean_entropy: mean, max_column_entropy: Number((mean * 2.2).toFixed(4)), retina_pixels: 46200 };
  });
  return {
    prediction_id: pid,
    image_id: imageId,
    model_id: "mdl-v230",
    model_version: "v2.3.0-attn-unet",
    weights_sha256: "sha256:81b2f94c0e7a23b109d4201f8a92c47e12d390ab45ef1234",
    n_samples: 10,
    seed: 0,
    created_at: hoursAgo(2),
    created_by: "dr.chen",
    metadata: {
      model: {
        model_version: "v2.3.0-attn-unet",
        architecture: "Attention U-Net",
        weights_sha256: "sha256:81b2f94c0e7a23b109d4201f8a92c47e12d390ab45ef1234",
        epoch: 84,
        trained_on_dataset: "OCT5k-v1.0",
        split_id: "patient-split-2026a",
        ontology_version: "oct-6band-v1",
        label_mapping: LABEL_MAPPING,
        dropout: 0.2,
        research_only: true,
        validation_metrics: DEMO_MODELS[0]!.metrics,
        disclaimers: [
          "DEMO MODE: Illustrative synthetic OCT volume and sample metrics for UI preview only.",
          "Not for clinical diagnosis or treatment decisions.",
        ],
      },
      inference_seconds: 1.42,
      device: "cuda:0 (Demo)",
      per_bscan,
      entropy_histogram_retina: {
        counts: [4200, 7800, 6100, 3900, 2100, 1250, 760, 440, 210, 95],
        edges: [0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0],
      },
      uncertainty_score: "normalised_predictive_entropy",
      disclaimers: [
        "DEMO MODE: Illustrative synthetic OCT data for preview purposes only.",
        "Model uncertainty represents MC-Dropout variance, not clinical certainty.",
      ],
    },
  };
}
