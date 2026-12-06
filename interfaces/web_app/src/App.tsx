import { lazy, Suspense, type ReactNode } from "react";
import { Route, Routes } from "react-router";
import { RequireAuth, RequirePermission } from "@/auth/AuthProvider";
import { AppShell } from "@/components/AppShell";
import { Loading } from "@/components/ui";
import { LoginPage } from "@/pages/LoginPage";
import { NotFoundPage } from "@/pages/NotFoundPage";

const DashboardPage = lazy(() => import("@/pages/DashboardPage").then((m) => ({ default: m.DashboardPage })));
const WorkspacePage = lazy(() => import("@/pages/WorkspacePage").then((m) => ({ default: m.WorkspacePage })));
const WorkspaceIndexPage = lazy(() => import("@/pages/WorkspacePage").then((m) => ({ default: m.WorkspaceIndexPage })));
const ImagesPage = lazy(() => import("@/pages/ImagesPage").then((m) => ({ default: m.ImagesPage })));
const ReviewsPage = lazy(() => import("@/pages/ImagesPage").then((m) => ({ default: m.ReviewsPage })));
const UploadPage = lazy(() => import("@/pages/UploadPage").then((m) => ({ default: m.UploadPage })));
const DatasetsPage = lazy(() => import("@/pages/CatalogPages").then((m) => ({ default: m.DatasetsPage })));
const ModelsPage = lazy(() => import("@/pages/CatalogPages").then((m) => ({ default: m.ModelsPage })));
const TrainingPage = lazy(() => import("@/pages/MlPages").then((m) => ({ default: m.TrainingPage })));
const ExperimentsPage = lazy(() => import("@/pages/MlPages").then((m) => ({ default: m.ExperimentsPage })));
const LearningQueuePage = lazy(() => import("@/pages/LearningQueuePage").then((m) => ({ default: m.LearningQueuePage })));
const AuditPage = lazy(() => import("@/pages/AdminPages").then((m) => ({ default: m.AuditPage })));
const UsersPage = lazy(() => import("@/pages/AdminPages").then((m) => ({ default: m.UsersPage })));
const OperationsPage = lazy(() => import("@/pages/OperationsPage").then((m) => ({ default: m.OperationsPage })));
const SettingsPage = lazy(() => import("@/pages/SettingsPage").then((m) => ({ default: m.SettingsPage })));

const wrap = (element: ReactNode) => (
  <Suspense
    fallback={
      <div className="flex min-h-[50vh] items-center justify-center">
        <Loading label="Loading workspace" />
      </div>
    }
  >
    {element}
  </Suspense>
);

const guard = (perm: string, element: ReactNode) => <RequirePermission perm={perm}>{wrap(element)}</RequirePermission>;

export function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route
        element={
          <RequireAuth>
            <AppShell />
          </RequireAuth>
        }
      >
        <Route index element={wrap(<DashboardPage />)} />
        <Route path="upload" element={guard("image:upload", <UploadPage />)} />
        <Route path="workspace" element={guard("image:read", <WorkspaceIndexPage />)} />
        <Route path="images" element={guard("image:read", <ImagesPage />)} />
        <Route path="images/:imageId" element={guard("image:read", <WorkspacePage />)} />
        <Route path="images/:imageId/:mode" element={guard("image:read", <WorkspacePage />)} />
        <Route path="reviews" element={guard("image:read", <ReviewsPage />)} />
        <Route path="annotations" element={guard("image:read", <ReviewsPage />)} />
        <Route path="datasets" element={guard("dataset:read", <DatasetsPage />)} />
        <Route path="models" element={guard("model:read", <ModelsPage />)} />
        <Route path="training" element={guard("job:read", <TrainingPage />)} />
        <Route path="experiments" element={guard("experiment:read", <ExperimentsPage />)} />
        <Route path="learning-queue" element={guard("learning:read", <LearningQueuePage />)} />
        <Route path="pipeline" element={guard("learning:read", <LearningQueuePage />)} />
        <Route path="users" element={guard("user:manage", <UsersPage />)} />
        <Route path="audit" element={guard("audit:read", <AuditPage />)} />
        <Route path="operations" element={guard("job:read", <OperationsPage />)} />
        <Route path="settings" element={wrap(<SettingsPage />)} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  );
}
