import { useQueryClient } from "@tanstack/react-query";
import { FileUp } from "lucide-react";
import { useRef, useState, type DragEvent } from "react";
import { Link, useNavigate } from "react-router";
import { Page } from "@/components/AppShell";
import { Button, Checkbox, Field, Input, KeyValue, Notice, PageHeader, ProgressBar, Section, Select } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { formatBytes } from "@/lib/format";
import { keys, useDatasets } from "@/lib/queries";
import { ImageSchema, PredictionSchema, type OctImage } from "@/lib/schemas";
import { ACCEPT, detectFormat, uploadFile, type UploadProgress } from "@/lib/upload";

const PHASES: Record<string, string> = {
  hashing: "Computing SHA-256 checksum",
  uploading: "Uploading encrypted chunks",
  verifying: "Verifying integrity on server",
  registering: "Parsing OCT volume",
  segmenting: "Running AI segmentation",
};
const LABEL_PATTERN = /^[A-Za-z0-9 ._\-/()#]*$/;
const PSEUDONYM = /^[A-Za-z0-9][A-Za-z0-9_-]{2,39}$/;

export function UploadPage() {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const datasets = useDatasets();
  const input = useRef<HTMLInputElement>(null);
  const abort = useRef<AbortController | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);
  const [label, setLabel] = useState("");
  const [pseudonym, setPseudonym] = useState("");
  const [datasetId, setDatasetId] = useState("");
  const [runSegmentation, setRunSegmentation] = useState(true);
  const [confirmNoPhi, setConfirmNoPhi] = useState(false);
  const [progress, setProgress] = useState<UploadProgress | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<{ image: OctImage; segmentationError?: string } | null>(null);
  const [dragging, setDragging] = useState(false);

  const choose = (f: File | null | undefined) => {
    setResult(null);
    setError(null);
    if (!f) return;
    const detected = detectFormat(f.name);
    setFile(f);
    setFileError("error" in detected ? detected.error : null);
  };
  const labelInvalid = !LABEL_PATTERN.test(label);
  const busy = progress !== null;

  const start = async () => {
    if (!file) return;
    const controller = new AbortController();
    abort.current = controller;
    setError(null);
    try {
      const upload = await uploadFile(file, "image", setProgress, controller.signal);
      setProgress({ phase: "registering", done: 1, total: 1 });
      const image = await api.post(
        "/images",
        { upload_id: upload.upload_id, case_label: label.trim(), dataset_id: datasetId || null, subject_pseudonym: pseudonym.trim() || null },
        { schema: ImageSchema, signal: controller.signal },
      );
      let segmentationError: string | undefined;
      if (runSegmentation) {
        setProgress({ phase: "segmenting", done: 0, total: 0 });
        try {
          await api.post(`/images/${image.image_id}/predictions`, {}, { schema: PredictionSchema, signal: controller.signal });
        } catch (err) {
          segmentationError = err instanceof ApiError ? err.userMessage : "Segmentation failed.";
        }
      }
      await qc.invalidateQueries({ queryKey: ["images"] });
      await qc.invalidateQueries({ queryKey: keys.dashboard });
      setResult({ image, segmentationError });
      if (!segmentationError) navigate(`/images/${image.image_id}`);
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") setError("Upload cancelled. Nothing was stored.");
      else setError(err instanceof ApiError ? err.userMessage : "Upload failed.");
    } finally {
      setProgress(null);
      abort.current = null;
    }
  };

  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setDragging(false);
    if (!busy) choose(e.dataTransfer.files[0]);
  };

  return (
    <Page>
      <PageHeader
        title="Upload OCT Volume"
        description="Import an OCT volume or B-scan with browser-side SHA-256 verification and resumable chunked upload."
        breadcrumbs={[{ label: "OCT Workspace", to: "/images" }, { label: "Upload OCT" }]}
      />
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]">
        <Section title="OCT Volume File">
          <div className="flex flex-col gap-5">
            <div
              onDragOver={(e) => {
                e.preventDefault();
                setDragging(true);
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={onDrop}
              className={`flex flex-col items-center gap-3 rounded-2xl border-2 border-dashed px-6 py-10 text-center transition-colors ${
                dragging ? "border-violet bg-lavender/65" : "border-line-strong bg-porcelain"
              }`}
            >
              <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-lavender text-violet">
                <FileUp size={24} aria-hidden="true" />
              </div>
              {file ? (
                <div>
                  <p className="font-semibold break-all text-ink">{file.name}</p>
                  <p className="text-xs text-muted">{formatBytes(file.size)}</p>
                </div>
              ) : (
                <p className="text-sm font-medium text-ink-2">Drag &amp; drop an OCT file here, or browse your workstation.</p>
              )}
              <input ref={input} type="file" accept={ACCEPT} className="sr-only" onChange={(e) => choose(e.target.files?.[0])} aria-label="OCT file" />
              <Button variant="secondary" onClick={() => input.current?.click()} disabled={busy}>
                {file ? "Choose another file" : "Browse Files"}
              </Button>
              <p className="text-xs text-muted">Supported formats: NRRD, NIfTI, MHA, TIFF, or PNG (greyscale volume).</p>
            </div>
            {fileError && <Notice tone="danger">{fileError}</Notice>}

            <Field
              label="Case Label"
              htmlFor="label"
              optional
              hint="De-identified study code (e.g. OCT-00048291-OD). Never enter patient names or national ID numbers."
              error={labelInvalid ? "Use letters, digits, spaces and . _ - / ( ) # only." : null}
            >
              <Input id="label" value={label} maxLength={80} invalid={labelInvalid} onChange={(e) => setLabel(e.target.value)} placeholder="e.g. OCT-00048291-OD" disabled={busy} />
            </Field>
            <Field
              label="Patient Pseudonym"
              htmlFor="pseudonym"
              optional
              hint="Required before approved corrections can enter the incremental learning pipeline."
              error={pseudonym && !PSEUDONYM.test(pseudonym.trim()) ? "Use 3 to 40 letters, digits, - or _." : null}
            >
              <Input id="pseudonym" value={pseudonym} maxLength={40} onChange={(e) => setPseudonym(e.target.value)} placeholder="e.g. SUBJ-0042" disabled={busy} />
            </Field>
            <Field label="Registered Dataset" htmlFor="dataset" optional hint="Link volume to a registered dataset version for provenance.">
              <Select id="dataset" value={datasetId} onChange={(e) => setDatasetId(e.target.value)} disabled={busy}>
                <option value="">Standalone scan</option>
                {datasets.data?.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.version}
                  </option>
                ))}
              </Select>
            </Field>

            <Checkbox
              label="Run automated segmentation after upload"
              description="Invokes the active champion model with default Monte Carlo Dropout samples."
              checked={runSegmentation}
              onChange={(e) => setRunSegmentation(e.target.checked)}
              disabled={busy}
            />
            <Checkbox
              label="Confirm volume contains no direct patient identifiers (PHI)"
              description="Verified across file name and header metadata."
              checked={confirmNoPhi}
              onChange={(e) => setConfirmNoPhi(e.target.checked)}
              disabled={busy}
            />

            {progress && (
              <div className="flex flex-col gap-2" aria-live="polite">
                <div className="flex justify-between text-xs font-medium">
                  <span className="text-ink">{PHASES[progress.phase]}</span>
                  {progress.total > 0 && (
                    <span className="tabular text-muted">
                      {formatBytes(progress.done)} / {formatBytes(progress.total)}
                    </span>
                  )}
                </div>
                <ProgressBar value={progress.total ? progress.done / progress.total : null} label={PHASES[progress.phase]} />
              </div>
            )}
            {error && <Notice tone="danger">{error}</Notice>}
            {result?.segmentationError && (
              <Notice
                tone="warning"
                title="Volume uploaded; segmentation skipped"
                action={
                  <Link to={`/images/${result.image.image_id}`}>
                    <Button size="sm" variant="primary">
                      Open in Workspace
                    </Button>
                  </Link>
                }
              >
                {result.segmentationError}
              </Notice>
            )}
            <div className="flex gap-2.5">
              <Button
                variant="primary"
                onClick={start}
                busy={busy}
                disabled={!file || !!fileError || labelInvalid || !confirmNoPhi || (!!pseudonym && !PSEUDONYM.test(pseudonym.trim()))}
              >
                Upload{runSegmentation ? " & Segment" : ""}
              </Button>
              {busy && <Button onClick={() => abort.current?.abort()}>Cancel</Button>}
            </div>
          </div>
        </Section>

        <Section title="Ingestion &amp; Governance Safeguards">
          <KeyValue
            items={[
              { label: "Integrity", value: "SHA-256 computed locally and verified server-side prior to persistence." },
              { label: "Storage", value: "Immutable content-addressed blobs with automatic deduplication." },
              { label: "Privacy", value: "Original workstation filenames are stripped before storage." },
              { label: "Geometry", value: "Pixel spacing and orientation are extracted and flagged until calibrated." },
              { label: "Audit Trail", value: "Every upload, registration, and inference pass is cryptographically logged." },
            ]}
          />
        </Section>
      </div>
    </Page>
  );
}
