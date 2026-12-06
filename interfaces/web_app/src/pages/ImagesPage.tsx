import { Eye, Search, Upload } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { useAuth } from "@/auth/AuthProvider";
import { Page } from "@/components/AppShell";
import { Button, DataTable, EmptyState, Input, Mono, PageHeader, Section, StatusBadge, Tabs } from "@/components/ui";
import { formatDateTime, formatRelative } from "@/lib/format";
import { useImages, useReviews } from "@/lib/queries";

const PAGE = 25;

export function ImagesPage() {
  const { can } = useAuth();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "";
  const offset = Number(params.get("offset") ?? 0);
  const [text, setText] = useState(q);
  useEffect(() => {
    const t = setTimeout(() => {
      if (text !== q) setParams(text ? { q: text } : {});
    }, 300);
    return () => clearTimeout(t);
  }, [text, q, setParams]);
  const images = useImages(q, offset, PAGE);
  const total = images.data?.total ?? 0;

  return (
    <Page wide>
      <PageHeader
        title="OCT Volumes"
        description="Select any registered OCT volume to open it in the Segmentation, Uncertainty, Annotation, and Comparison workspace."
        actions={
          can("image:upload") && (
            <Link to="/upload">
              <Button variant="primary" icon={<Upload size={15} />}>
                Upload OCT
              </Button>
            </Link>
          )
        }
      />
      <Section flush>
        <div className="flex flex-wrap items-center gap-3 border-b border-line px-5 py-3.5">
          <div className="relative w-80">
            <Search size={15} className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-faint" />
            <Input aria-label="Search by case label or image ID" placeholder="Search case label or image ID…" value={text} onChange={(e) => setText(e.target.value)} className="pl-9" />
          </div>
          <span className="tabular ml-auto text-xs font-medium text-muted">{images.data ? `${total} volume${total === 1 ? "" : "s"}` : ""}</span>
        </div>
        <DataTable
          caption="OCT images"
          loading={images.isPending}
          error={images.error}
          onRetry={() => images.refetch()}
          rows={images.data?.items}
          rowKey={(r) => r.image_id}
          onRowClick={(r) => navigate(`/images/${r.image_id}`)}
          empty={
            <div className="p-6">
              <EmptyState title={q ? "No OCT volumes match this search" : "No OCT volumes uploaded yet"} icon={<Eye size={20} />}>
                {q ? "Check the case label or image ID." : "Upload an OCT volume to run segmentation and expert annotation."}
              </EmptyState>
            </div>
          }
          columns={[
            { key: "case", header: "Case Label", cell: (r) => <span className="font-semibold text-ink">{r.case_label}</span> },
            { key: "id", header: "Image ID", cell: (r) => <Mono className="text-muted">{r.image_id.slice(0, 14)}</Mono> },
            { key: "bscans", header: "B-scans", align: "right", cell: (r) => r.shape[0] },
            { key: "dims", header: "Dimensions", align: "right", cell: (r) => `${r.shape[1]} × ${r.shape[2]}` },
            { key: "pred", header: "Predictions", align: "right", cell: (r) => r.predictions },
            { key: "ann", header: "Annotations", align: "right", cell: (r) => r.annotations },
            { key: "by", header: "Uploaded By", cell: (r) => r.created_by },
            { key: "when", header: "Uploaded", cell: (r) => <span title={formatDateTime(r.created_at)}>{formatRelative(r.created_at)}</span> },
          ]}
        />
        {total > PAGE && (
          <div className="flex items-center justify-end gap-2 border-t border-line px-5 py-3">
            <span className="tabular mr-2 text-xs text-muted">
              {offset + 1}–{Math.min(offset + PAGE, total)} of {total}
            </span>
            <Button size="sm" disabled={offset === 0} onClick={() => setParams({ ...(q ? { q } : {}), offset: String(Math.max(0, offset - PAGE)) })}>
              Previous
            </Button>
            <Button size="sm" disabled={offset + PAGE >= total} onClick={() => setParams({ ...(q ? { q } : {}), offset: String(offset + PAGE) })}>
              Next
            </Button>
          </div>
        )}
      </Section>
    </Page>
  );
}

const STATUSES = ["submitted", "draft", "approved", "rejected"] as const;
type ReviewStatus = (typeof STATUSES)[number];
const STATUS_TABS: Record<ReviewStatus, string> = {
  submitted: "Awaiting Review",
  draft: "Drafts",
  approved: "Approved",
  rejected: "Changes Requested",
};

export function ReviewsPage() {
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const status = (STATUSES.includes(params.get("status") as ReviewStatus) ? params.get("status") : "submitted") as ReviewStatus;
  const reviews = useReviews(status);
  return (
    <Page wide>
      <PageHeader
        title="Annotations & Expert Review"
        description="Track expert boundary corrections through draft, two-person review, and ground-truth approval. Click any row to open it in the OCT Annotation & Comparison workspace."
      />
      <Section flush>
        <div className="px-5 pt-2">
          <Tabs label="Annotation status" value={status} onChange={(s) => setParams({ status: s })} tabs={STATUSES.map((s) => ({ id: s, label: STATUS_TABS[s] }))} />
        </div>
        <DataTable
          caption={STATUS_TABS[status]}
          loading={reviews.isPending}
          error={reviews.error}
          onRetry={() => reviews.refetch()}
          rows={reviews.data}
          rowKey={(r) => r.annotation_id}
          onRowClick={(r) => navigate(`/images/${r.image_id}?annotation=${r.annotation_id}&tab=annotation`)}
          empty={
            <p className="px-5 py-8 text-center text-sm text-muted">
              {status === "submitted" ? "No annotations currently awaiting expert review." : `No ${STATUS_TABS[status].toLowerCase()}.`}
            </p>
          }
          columns={[
            { key: "case", header: "Case Label", cell: (r) => <span className="font-semibold text-ink">{r.case_label}</span> },
            { key: "status", header: "Status", cell: (r) => <StatusBadge status={r.status} /> },
            { key: "gt", header: "Ground Truth", cell: (r) => (r.ground_truth ? <span className="font-semibold text-ok">Yes</span> : <span className="text-muted">No</span>) },
            { key: "rev", header: "Rev.", align: "right", cell: (r) => r.revision ?? "—" },
            { key: "author", header: "Annotator", cell: (r) => r.author_name ?? r.author },
            { key: "edited", header: "Edited B-scans", cell: (r) => r.summary.edited_bscans?.map((k) => k + 1).join(", ") || "—" },
            { key: "changed", header: "Changed px", align: "right", cell: (r) => r.summary.changed_pixels?.toLocaleString() ?? "—" },
            { key: "note", header: "Note", cell: (r) => <span className="line-clamp-1 max-w-xs text-ink-2">{r.note || "—"}</span> },
            { key: "updated", header: "Updated", cell: (r) => formatRelative(r.events[r.events.length - 1]?.created_at) },
            {
              key: "you",
              header: "",
              cell: (r) =>
                r.status === "submitted" ? (
                  r.can_review ? (
                    <span className="text-xs font-semibold text-violet">Review →</span>
                  ) : (
                    <span className="text-xs text-muted">Author cannot self-review</span>
                  )
                ) : null,
            },
          ]}
        />
      </Section>
    </Page>
  );
}
