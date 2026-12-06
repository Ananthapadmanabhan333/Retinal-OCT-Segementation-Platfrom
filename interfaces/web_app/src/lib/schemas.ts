import { z } from "zod";

/** Response schemas: the client validates what it renders, and ignores unknown fields. */
const ts = z.string();
const nts = z.string().nullable();
const json = z.record(z.string(), z.unknown());

export const UserSchema = z.object({
  id: z.string(),
  username: z.string(),
  display_name: z.string(),
  email: z.string().nullable(),
  roles: z.array(z.string()),
  mfa_enabled: z.boolean(),
  must_change_password: z.boolean(),
  last_login_at: nts.optional(),
});
export type User = z.infer<typeof UserSchema>;

export const StageSchema = z.enum(["full", "mfa_pending", "mfa_enroll", "password_change"]);
export type Stage = z.infer<typeof StageSchema>;

export const MeSchema = z.object({
  user: UserSchema,
  permissions: z.array(z.string()),
  stage: StageSchema,
  csrf_token: z.string().nullable(),
  session_expires_at: nts,
  idle_timeout_minutes: z.number(),
  preferences: json,
  roles_catalog: z.record(z.string(), z.object({ label: z.string(), description: z.string() })),
});
export type Me = z.infer<typeof MeSchema>;

export const LoginSchema = z.object({ stage: StageSchema, csrf_token: z.string(), user: UserSchema.optional() });

export const AdminUserSchema = z.object({
  id: z.string(),
  username: z.string(),
  display_name: z.string(),
  email: z.string().nullable(),
  roles: z.array(z.string()),
  is_active: z.boolean(),
  mfa_enabled: z.boolean(),
  must_change_password: z.boolean(),
  locked_until: nts,
  created_at: ts,
  last_login_at: nts,
  password_changed_at: nts,
  active_sessions: z.number(),
});
export type AdminUser = z.infer<typeof AdminUserSchema>;

export const GeometrySchema = z.object({
  size_xyz: z.array(z.number()),
  spacing_xyz: z.array(z.number()),
  origin_xyz: z.array(z.number()),
  direction: z.array(z.number()),
  calibration_verified: z.boolean(),
  note: z.string().optional(),
});

export const ImageSchema = z.object({
  image_id: z.string(),
  blob: z.string(),
  format: z.string(),
  geometry: GeometrySchema,
  dtype: z.string(),
  shape: z.tuple([z.number(), z.number(), z.number()]),
  case_label: z.string(),
  dataset_id: z.string().nullable(),
  created_at: ts,
  created_by: z.string(),
  deduplicated: z.boolean().optional(),
  subject_pseudonym: z.string().nullable().optional(),
});
export type OctImage = z.infer<typeof ImageSchema>;

export const ImageListSchema = z.object({
  items: z.array(ImageSchema.extend({ predictions: z.number(), annotations: z.number() })),
  total: z.number(),
  limit: z.number(),
  offset: z.number(),
});

export const AnnotationStatusSchema = z.enum(["draft", "submitted", "approved", "rejected"]);
export type AnnotationStatus = z.infer<typeof AnnotationStatusSchema>;

export const ImageDetailSchema = ImageSchema.extend({
  subject_pseudonym: z.string().nullable(),
  predictions: z.array(z.object({ prediction_id: z.string(), model_version: z.string(), n_samples: z.number(), created_at: ts })),
  annotations: z.array(
    z.object({
      annotation_id: z.string(),
      status: AnnotationStatusSchema.nullable(),
      created_at: ts,
      parent_prediction_id: z.string().nullable(),
      parent_annotation_id: z.string().nullable(),
    }),
  ),
});
export type ImageDetail = z.infer<typeof ImageDetailSchema>;

export const PerBscanSchema = z.object({
  bscan: z.number(),
  retina_mean_entropy: z.number().nullable(),
  max_column_entropy: z.number().nullable(),
  retina_pixels: z.number(),
});

export const ModelInfoSchema = z.looseObject({
  model_version: z.string(),
  architecture: z.string(),
  weights_sha256: z.string(),
  epoch: z.number(),
  trained_on_dataset: z.string(),
  split_id: z.string().nullable(),
  ontology_version: z.string(),
  label_mapping: z.record(z.string(), z.string()),
  dropout: z.number(),
  research_only: z.boolean(),
  validation_metrics: z.record(z.string(), z.number()),
  disclaimers: z.array(z.string()),
});

export const PredictionSchema = z.object({
  prediction_id: z.string(),
  image_id: z.string(),
  model_id: z.string(),
  model_version: z.string(),
  weights_sha256: z.string(),
  n_samples: z.number(),
  seed: z.number(),
  created_at: ts,
  created_by: z.string(),
  metadata: z.looseObject({
    model: ModelInfoSchema,
    inference_seconds: z.number(),
    device: z.string(),
    per_bscan: z.array(PerBscanSchema),
    entropy_histogram_retina: z.object({ counts: z.array(z.number()), edges: z.array(z.number()) }).nullable(),
    uncertainty_score: z.string(),
    disclaimers: z.array(z.string()),
  }),
});
export type Prediction = z.infer<typeof PredictionSchema>;

export const AnnotationSchema = z.object({
  annotation_id: z.string(),
  image_id: z.string(),
  parent_prediction_id: z.string().nullable(),
  parent_annotation_id: z.string().nullable(),
  author: z.string(),
  author_name: z.string().nullable(),
  note: z.string(),
  source: z.string(),
  created_at: ts,
  summary: z.looseObject({
    labelled_fraction: z.number(),
    changed_pixels: z.number().optional(),
    edited_bscans: z.array(z.number()).optional(),
  }),
  status: AnnotationStatusSchema,
  events: z.array(
    z.object({ status: AnnotationStatusSchema, actor: z.string(), actor_name: z.string().nullable(), statement: z.string(), created_at: ts }),
  ),
  governance_note: z.string(),
  case_label: z.string().optional(),
  can_review: z.boolean().optional(),
  root_prediction_id: z.string().nullable(),
  model_version: z.string().nullable(),
  revision: z.number().nullable(),
  quality: z
    .looseObject({
      version: z.string(),
      blocking: z.array(z.string()),
      warnings: z.array(z.object({ code: z.string(), count: z.number(), bscans: z.array(z.number()), message: z.string() })),
    })
    .nullable(),
  boundaries_blob: z.string().nullable(),
  subject_pseudonym: z.string().nullable(),
  ground_truth: z.boolean(),
});
export type Annotation = z.infer<typeof AnnotationSchema>;
export type QualityWarning = NonNullable<Annotation["quality"]>["warnings"][number];

export const HistorySchema = z.object({
  annotation_id: z.string(),
  original_prediction: z
    .object({ prediction_id: z.string(), model_version: z.string(), created_at: ts, n_samples: z.number(), labels_blob: z.string() })
    .nullable(),
  revisions: z.array(AnnotationSchema.extend({ is_selected: z.boolean() })),
  later_revisions: z.array(AnnotationSchema),
  ground_truth_annotation_id: z.string().nullable(),
  ground_truth_rule: z.string(),
});

export const ComparisonSchema = z.object({
  annotation_id: z.string(),
  against: z.object({ kind: z.string(), id: z.string() }),
  changed_pixels: z.number(),
  changed_fraction: z.number(),
  per_bscan_changed: z.record(z.string(), z.number()),
  dice_per_band: z.record(z.string(), z.number().nullable()),
  boundary_shift: z.array(z.object({ boundary: z.number(), mean_px: z.number().nullable(), max_px: z.number().nullable(), columns_moved: z.number() })),
});
export type Comparison = z.infer<typeof ComparisonSchema>;

export const ReviewRegionsSchema = z.object({
  prediction_id: z.string(),
  uncertainty_kind: z.string(),
  anatomical_findings: z.array(z.object({ kind: z.string(), bscan: z.number(), x0: z.number(), x1: z.number(), columns: z.number() })),
  anatomical_findings_total: z.number(),
  uncertainty_ranking: z.array(z.object({ bscan: z.number(), x0: z.number(), x1: z.number(), y0: z.number(), y1: z.number(), score: z.number() })),
  segments_ranked: z.number(),
  segment_width_px: z.number(),
  note: z.string(),
});
export type ReviewRegions = z.infer<typeof ReviewRegionsSchema>;

export const LearningEntrySchema = z.object({
  id: z.string(),
  annotation_id: z.string(),
  image_id: z.string(),
  case_label: z.string().nullable(),
  eligible: z.boolean(),
  reasons: z.array(z.string()),
  provenance: z.record(z.string(), z.unknown()),
  criteria_version: z.string(),
  created_at: ts,
  status: z.enum(["queued", "ineligible", "superseded", "withdrawn"]),
  author: z.string().nullable(),
  annotation_status: z.string(),
  events: z.array(z.object({ status: z.string(), actor: z.string(), reason: z.string(), at: ts })),
});
export type LearningEntry = z.infer<typeof LearningEntrySchema>;
export const LearningQueueSchema = z.object({
  items: z.array(LearningEntrySchema),
  counts: z.record(z.string(), z.number()),
  criteria: z.array(z.string()),
});

export const ModelSchema = z.object({
  id: z.string(),
  version: z.string(),
  architecture: z.string(),
  weights_sha256: z.string(),
  manifest_path: z.string(),
  run_name: z.string(),
  dataset_version: z.string(),
  split_id: z.string().nullable(),
  ontology_version: z.string(),
  label_mapping: z.record(z.string(), z.string()),
  metrics: z.record(z.string(), z.number()),
  epoch: z.number(),
  dropout: z.number(),
  research_only: z.boolean(),
  status: z.enum(["registered", "candidate", "validated", "gates_failed", "approved", "rejected", "active", "superseded", "retired"]),
  notes: z.string(),
  registered_at: ts,
  registered_by: z.string(),
  status_changed_at: nts,
  predictions: z.number().nullable(),
  parent_model_id: z.string().nullable().optional(),
  method: z.string().nullable().optional(),
  simulated: z.boolean().optional(),
});
export type RegisteredModel = z.infer<typeof ModelSchema>;

export const GateSummarySchema = z.object({
  id: z.string(),
  model_id: z.string(),
  champion_id: z.string(),
  job_id: z.string().nullable(),
  passed: z.boolean(),
  policy_version: z.string(),
  policy_status: z.string(),
  policy_hash: z.string(),
  gate_set_uses: z.number(),
  created_at: ts,
  gates: z.array(z.object({ key: z.string(), title: z.string(), passed: z.boolean(), evaluable: z.boolean(), detail: z.string() })),
  summary: json.nullable(),
  policy_note: z.string(),
});
export type GateSummary = z.infer<typeof GateSummarySchema>;

export const LifecycleSchema = z.object({
  model: ModelSchema,
  lineage: json,
  parent: ModelSchema.nullable(),
  champion: ModelSchema.nullable(),
  is_champion: z.boolean(),
  events: z.array(z.object({ seq: z.number(), event: z.string(), status: z.string(), actor: z.string(), statement: z.string(), details: json, at: ts })),
  gate_reports: z.array(GateSummarySchema),
  latest_against_champion: GateSummarySchema.nullable(),
  approval_blockers: z.array(z.string()),
  was_active: z.boolean(),
  requested_by: z.string().nullable(),
});
export type Lifecycle = z.infer<typeof LifecycleSchema>;

export const ModelCandidateSchema = z.object({
  path: z.string(),
  run: z.string(),
  architecture: z.string(),
  epoch: z.number(),
  metrics: z.record(z.string(), z.number()),
  dataset_version: z.string(),
  registered: z.boolean(),
  has_config: z.boolean(),
});

export const DatasetSchema = z.object({
  id: z.string(),
  version: z.string(),
  name: z.string(),
  index_path: z.string(),
  index_sha256: z.string(),
  summary: z.looseObject({
    n_bscans: z.number(),
    n_volumes: z.number(),
    n_subjects: z.number(),
    n_annotations: z.number(),
    n_annotations_excluded: z.number(),
    diagnosis_groups: z.record(z.string(), z.number()),
    devices: z.array(z.string()),
    ontology_version: z.string().nullable(),
    sources: z.array(z.looseObject({ source_id: z.string(), licence: z.string().optional(), commercial_use: z.string().optional() })),
    splits: z.array(z.looseObject({ split_id: z.string(), counts: z.unknown() })),
  }),
  research_only: z.boolean(),
  status: z.string(),
  notes: z.string(),
  registered_at: ts,
  registered_by: z.string(),
  integrity: z.string().optional(),
});
export type Dataset = z.infer<typeof DatasetSchema>;

export const JobSchema = z.object({
  id: z.string(),
  kind: z.enum(["train", "compare", "uncertainty", "learn", "gates"]),
  params: json,
  status: z.enum(["queued", "running", "succeeded", "failed", "cancelled"]),
  progress: z.number(),
  message: z.string(),
  created_at: ts,
  created_by: z.string(),
  started_at: nts,
  finished_at: nts,
  exit_code: z.number().nullable(),
  result: json,
  cancel_requested: z.boolean(),
  worker: z.string().nullable(),
});
export type Job = z.infer<typeof JobSchema>;

export const ConfigSchema = z.object({
  path: z.string(),
  valid: z.boolean(),
  name: z.string().optional(),
  architecture: z.string().optional(),
  epochs: z.number().optional(),
  dataset_version: z.string().optional(),
  error: z.string().optional(),
});

export const ComputeSchema = z.object({
  gpu: z.looseObject({
    available: z.boolean(),
    name: z.string().optional(),
    utilization_pct: z.number().optional(),
    memory_used_mib: z.number().optional(),
    memory_total_mib: z.number().optional(),
    processes: z.array(z.object({ pid: z.string(), name: z.string(), memory: z.string() })).optional(),
  }),
  worker: z.looseObject({ state: z.string(), age_seconds: z.number(), alive: z.boolean(), job_id: z.string().nullable() }).nullable(),
});

export const ExperimentSchema = z.object({
  run: z.string(),
  name: z.string().nullable(),
  description: z.string().nullable().optional(),
  architecture: z.string().nullable(),
  seed: z.number().nullable(),
  max_epochs: z.number().nullable(),
  dataset_version: z.string().nullable(),
  split_id: z.string().nullable(),
  experiment: z.string().nullable(),
  epochs_run: z.number(),
  best_epoch: z.number().nullable().optional(),
  best_metrics: z.record(z.string(), z.number()),
  last: z.record(z.string(), z.number().nullable()),
  state: z.string(),
  has_report: z.boolean(),
  modified: ts,
});
export type Experiment = z.infer<typeof ExperimentSchema>;

export const ExperimentDetailSchema = ExperimentSchema.extend({
  config: json.nullable(),
  history: z.array(z.record(z.string(), z.number())),
});

export const ReportListSchema = z.array(z.object({ id: z.string(), kind: z.string(), modified: ts }));
export const ReportSchema = z.object({ markdown: z.string(), path: z.string() });

export const AuditItemSchema = z.object({
  seq: z.number(),
  ts: ts,
  actor_id: z.string().nullable(),
  actor: z.string(),
  action: z.string(),
  object_type: z.string(),
  object_id: z.string(),
  details: json,
  ip: z.string().nullable(),
  hash: z.string(),
  prev_hash: z.string(),
});
export type AuditItem = z.infer<typeof AuditItemSchema>;
export const AuditPageSchema = z.object({ items: z.array(AuditItemSchema), next_before_seq: z.number().nullable() });
export const AuditVerifySchema = z.object({
  valid: z.boolean(),
  records: z.number(),
  head: z.string().optional(),
  broken_at_seq: z.number().optional(),
  verified_at: ts,
});

export const DashboardSchema = z.object({
  counts: z.object({
    images: z.number(),
    predictions_24h: z.number(),
    awaiting_review: z.number(),
    approved: z.number(),
    my_drafts: z.number(),
    jobs_running: z.number(),
    jobs_queued: z.number(),
    audit_records: z.number(),
  }),
  active_model: z
    .object({
      id: z.string(),
      version: z.string(),
      architecture: z.string(),
      dataset_version: z.string(),
      metrics: z.record(z.string(), z.number()),
      status_changed_at: nts,
      research_only: z.boolean(),
    })
    .nullable(),
  recent_images: z.array(z.object({ image_id: z.string(), case_label: z.string(), created_at: ts, shape: z.array(z.number()) })),
  activity: z.array(z.object({ seq: z.number(), ts: ts, actor: z.string(), action: z.string(), object_type: z.string(), object_id: z.string() })),
});

export const SettingsSchema = z.object({
  values: z.record(z.string(), z.union([z.number(), z.boolean()])),
  defaults: z.record(z.string(), z.union([z.number(), z.boolean()])),
  editable: z.boolean(),
  server: z.record(z.string(), z.union([z.number(), z.string()])),
});

export const TokenSchema = z.object({
  id: z.string(),
  name: z.string(),
  prefix: z.string(),
  created_at: ts,
  expires_at: ts,
  last_used_at: nts,
  revoked_at: nts,
  token: z.string().optional(),
  notice: z.string().optional(),
});
export type ApiToken = z.infer<typeof TokenSchema>;

export const OperationsSchema = z.object({
  api_version: z.string(),
  champion: z
    .object({ id: z.string(), version: z.string(), since: nts, deployable: z.boolean(), reason: z.string().nullable(), legacy: z.boolean() })
    .nullable(),
  models: z.record(z.string(), z.number()),
  jobs: z.record(z.string(), z.number()),
  worker: z.looseObject({ worker: z.string(), state: z.string(), job_id: z.string().nullable().optional(), ts: z.string() }).nullable(),
  errors: z.array(
    z.object({
      fingerprint: z.string(),
      component: z.string(),
      error_type: z.string(),
      message: z.string(),
      route: z.string(),
      count: z.number(),
      first_seen: z.string(),
      last_seen: z.string(),
      last_request_id: z.string(),
      frames: z.array(z.string()),
    }),
  ),
  last_backup: z.object({ at: z.string(), name: z.string() }).nullable(),
  database_revision: z.string().nullable(),
  encryption_at_rest: z.boolean(),
  tls: z.boolean(),
  inference: z.looseObject({ mode: z.string(), url: z.string().optional(), health: z.looseObject({ status: z.string() }).optional() }),
  gpu: z.looseObject({ available: z.boolean() }).nullable(),
});
export type Operations = z.infer<typeof OperationsSchema>;
