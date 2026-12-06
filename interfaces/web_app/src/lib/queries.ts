import { useMutation, useQuery, useQueryClient, type QueryKey } from "@tanstack/react-query";
import { z } from "zod";
import { api } from "./api";
import {
  AdminUserSchema,
  AnnotationSchema,
  AuditPageSchema,
  AuditVerifySchema,
  ComputeSchema,
  ConfigSchema,
  DashboardSchema,
  DatasetSchema,
  ExperimentDetailSchema,
  ExperimentSchema,
  ComparisonSchema,
  HistorySchema,
  ImageDetailSchema,
  LearningQueueSchema,
  ReviewRegionsSchema,
  ImageListSchema,
  ImageSchema,
  JobSchema,
  MeSchema,
  ModelCandidateSchema,
  LifecycleSchema,
  ModelSchema,
  OperationsSchema,
  PredictionSchema,
  ReportListSchema,
  ReportSchema,
  SettingsSchema,
  TokenSchema,
} from "./schemas";

export const keys = {
  me: ["me"] as const,
  dashboard: ["dashboard"] as const,
  images: (q: string, offset: number) => ["images", q, offset] as const,
  image: (id: string) => ["image", id] as const,
  prediction: (id: string) => ["prediction", id] as const,
  annotations: (imageId: string) => ["annotations", imageId] as const,
  reviews: (status: string) => ["reviews", status] as const,
  models: ["models"] as const,
  modelCandidates: ["models", "candidates"] as const,
  lifecycle: (id: string) => ["models", "lifecycle", id] as const,
  datasets: ["datasets"] as const,
  dataset: (id: string) => ["dataset", id] as const,
  datasetCandidates: ["datasets", "candidates"] as const,
  jobs: ["jobs"] as const,
  configs: ["configs"] as const,
  compute: ["compute"] as const,
  experiments: ["experiments"] as const,
  experiment: (run: string) => ["experiment", run] as const,
  reports: ["reports"] as const,
  report: (id: string) => ["report", id] as const,
  users: ["users"] as const,
  tokens: ["tokens"] as const,
  settings: ["settings"] as const,
  audit: (filters: Record<string, string>) => ["audit", filters] as const,
};

export const useMe = () =>
  useQuery({ queryKey: keys.me, queryFn: () => api.get("/auth/me", { schema: MeSchema, quietUnauthorized: true }), retry: false });

export const useDashboard = () =>
  useQuery({ queryKey: keys.dashboard, queryFn: () => api.get("/dashboard", { schema: DashboardSchema }), refetchInterval: 30_000 });

export const useImages = (q: string, offset: number, limit = 25) =>
  useQuery({
    queryKey: keys.images(q, offset),
    queryFn: () => api.get(`/images?q=${encodeURIComponent(q)}&offset=${offset}&limit=${limit}`, { schema: ImageListSchema }),
    placeholderData: (prev) => prev,
  });

export const useImage = (id: string) =>
  useQuery({ queryKey: keys.image(id), queryFn: () => api.get(`/images/${id}`, { schema: ImageDetailSchema }) });

export const usePrediction = (id: string | null) =>
  useQuery({
    queryKey: keys.prediction(id ?? ""),
    queryFn: () => api.get(`/predictions/${id}`, { schema: PredictionSchema }),
    enabled: !!id,
    staleTime: Infinity, // predictions are immutable
  });

export const useAnnotations = (imageId: string) =>
  useQuery({ queryKey: keys.annotations(imageId), queryFn: () => api.get(`/images/${imageId}/annotations`, { schema: z.array(AnnotationSchema) }) });

export const useReviews = (status: string) =>
  useQuery({ queryKey: keys.reviews(status), queryFn: () => api.get(`/reviews?status=${status}`, { schema: z.array(AnnotationSchema) }) });

export const useHistory = (aid: string | null) =>
  useQuery({ queryKey: ["history", aid], queryFn: () => api.get(`/annotations/${aid}/history`, { schema: HistorySchema }), enabled: !!aid });

export const useComparison = (aid: string | null, against: "original" | "parent") =>
  useQuery({
    queryKey: ["comparison", aid, against],
    queryFn: () => api.get(`/annotations/${aid}/comparison?against=${against}`, { schema: ComparisonSchema }),
    enabled: !!aid,
    staleTime: Infinity, // versions are immutable
  });

export const useReviewRegions = (pid: string | null, kind: string, top: number) =>
  useQuery({
    queryKey: ["review-regions", pid, kind, top],
    queryFn: () => api.get(`/predictions/${pid}/review-regions?kind=${kind}&top=${top}`, { schema: ReviewRegionsSchema }),
    enabled: !!pid,
    staleTime: Infinity,
  });

export const useLearningQueue = () => useQuery({ queryKey: ["learning-queue"], queryFn: () => api.get("/learning-queue", { schema: LearningQueueSchema }) });

export const useModels = () => useQuery({ queryKey: keys.models, queryFn: () => api.get("/models", { schema: z.array(ModelSchema) }) });
export const useLifecycle = (id: string | null) =>
  useQuery({ queryKey: keys.lifecycle(id ?? ""), queryFn: () => api.get(`/models/${id}/lifecycle`, { schema: LifecycleSchema }), enabled: !!id });
export const useModelCandidates = (enabled: boolean) =>
  useQuery({ queryKey: keys.modelCandidates, queryFn: () => api.get("/models/candidates", { schema: z.array(ModelCandidateSchema) }), enabled });

export const useDatasets = () => useQuery({ queryKey: keys.datasets, queryFn: () => api.get("/datasets", { schema: z.array(DatasetSchema) }) });
export const useDataset = (id: string | null) =>
  useQuery({ queryKey: keys.dataset(id ?? ""), queryFn: () => api.get(`/datasets/${id}`, { schema: DatasetSchema }), enabled: !!id });
export const useDatasetCandidates = (enabled: boolean) =>
  useQuery({
    queryKey: keys.datasetCandidates,
    queryFn: () => api.get("/datasets/candidates", { schema: z.array(z.object({ path: z.string(), version: z.string(), registered: z.boolean() })) }),
    enabled,
  });

export const useJobs = () =>
  useQuery({
    queryKey: keys.jobs,
    queryFn: () => api.get("/jobs", { schema: z.array(JobSchema) }),
    refetchInterval: (q) => (q.state.data?.some((j) => j.status === "running" || j.status === "queued") ? 4000 : 20_000),
  });
export const useConfigs = () => useQuery({ queryKey: keys.configs, queryFn: () => api.get("/jobs/configs", { schema: z.array(ConfigSchema) }) });
export const useCompute = () =>
  useQuery({ queryKey: keys.compute, queryFn: () => api.get("/system/compute", { schema: ComputeSchema }), refetchInterval: 10_000 });
export const useJobLog = (id: string | null) =>
  useQuery({
    queryKey: ["job-log", id],
    queryFn: () => api.get<{ lines: string[]; truncated: boolean }>(`/jobs/${id}/log?tail=400`),
    enabled: !!id,
    refetchInterval: 4000,
  });

export const useExperiments = () =>
  useQuery({ queryKey: keys.experiments, queryFn: () => api.get("/experiments", { schema: z.array(ExperimentSchema) }), refetchInterval: 30_000 });
export const useExperiment = (run: string | null) =>
  useQuery({ queryKey: keys.experiment(run ?? ""), queryFn: () => api.get(`/experiments/${encodeURIComponent(run!)}`, { schema: ExperimentDetailSchema }), enabled: !!run });
export const useReports = () => useQuery({ queryKey: keys.reports, queryFn: () => api.get("/reports", { schema: ReportListSchema }) });
export const useReport = (id: string | null) =>
  useQuery({ queryKey: keys.report(id ?? ""), queryFn: () => api.get(`/reports/view?id=${encodeURIComponent(id!)}`, { schema: ReportSchema }), enabled: !!id });

export const useUsers = () => useQuery({ queryKey: keys.users, queryFn: () => api.get("/users", { schema: z.array(AdminUserSchema) }) });
export const useTokens = () => useQuery({ queryKey: keys.tokens, queryFn: () => api.get("/auth/tokens", { schema: z.array(TokenSchema) }) });
export const useSystemSettings = () => useQuery({ queryKey: keys.settings, queryFn: () => api.get("/settings/system", { schema: SettingsSchema }) });
export const useOperations = (enabled = true) =>
  useQuery({
    queryKey: ["operations"] as const,
    queryFn: () => api.get("/system/operations", { schema: OperationsSchema }),
    refetchInterval: 30_000,
    enabled,
  });

export const useAudit = (filters: Record<string, string>, beforeSeq: number | null) =>
  useQuery({
    queryKey: [...keys.audit(filters), beforeSeq] as QueryKey,
    queryFn: () => {
      const params = new URLSearchParams({ limit: "50", ...Object.fromEntries(Object.entries(filters).filter(([, v]) => v)) });
      if (beforeSeq) params.set("before_seq", String(beforeSeq));
      return api.get(`/audit?${params}`, { schema: AuditPageSchema });
    },
    placeholderData: (prev) => prev,
  });

export const useVerifyAudit = () => useMutation({ mutationFn: () => api.get("/audit/verify", { schema: AuditVerifySchema }) });

export { ImageSchema };

/** Mutation helper that invalidates the given query keys on success. */
export function useAction<TVars, TResult>(fn: (vars: TVars) => Promise<TResult>, invalidate: QueryKey[] = []) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: () => Promise.all(invalidate.map((key) => qc.invalidateQueries({ queryKey: key }))),
  });
}
