import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, FileUp, RotateCcw, Trash2, UploadCloud } from "lucide-react";
import { useCallback, useMemo, useRef, useState, type DragEvent } from "react";
import {
  Alert, Badge, Button, Card, CardBody, CardHeader, EmptyState, Modal, PageHeader, ProgressBar, Select, Spinner, StatusBadge, TableWrap, Td, Th,
} from "@/components/ui";
import { cn, errorMessage, formatBytes, formatDate, formatNumber, formatPercent } from "@/lib/utils";
import { api } from "@/services/api";
import type { DatasetVersion, MappingTarget, NormalisedPreview, Upload, ValidationReport } from "@/types";

type Step = "select" | "map" | "review";

/* ------------------------------------------------------------ Upload flow */

function Dropzone({ onFile, accept, maxMb, busy, progress }: { onFile: (f: File) => void; accept: string[]; maxMb: number; busy: boolean; progress: number }) {
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setOver(false);
    const file = e.dataTransfer.files?.[0];
    if (file && !busy) onFile(file);
  };
  return (
    <div onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)} onDrop={onDrop}
      className={cn("flex flex-col items-center justify-center rounded-panel border-2 border-dashed px-6 py-12 text-center transition-colors",
        over ? "border-accent bg-accent/[0.05]" : "border-border hover:border-muted")}>
      <span className="flex h-12 w-12 items-center justify-center rounded-full bg-accent/10 text-accent"><UploadCloud className="h-6 w-6" aria-hidden /></span>
      {busy ? (
        <div className="mt-5 w-full max-w-xs">
          <p className="text-sm text-fg">{progress < 1 ? "Uploading" : "Reading the file and detecting columns"}</p>
          <ProgressBar value={progress} className="mt-3" />
        </div>
      ) : (
        <>
          <p className="mt-4 text-[15px] font-medium text-fg">Drop a catalog file here</p>
          <p className="mt-1 text-[13px] text-fg-2">{accept.map((a) => a.replace(".", "").toUpperCase()).join(", ")} - up to {maxMb} MB</p>
          <Button variant="secondary" className="mt-5" onClick={() => input.current?.click()}><FileUp className="h-4 w-4" />Choose file</Button>
        </>
      )}
      <input ref={input} type="file" className="sr-only" accept={accept.join(",")} aria-label="Dataset file"
        onChange={(e) => { const f = e.target.files?.[0]; if (f) onFile(f); e.target.value = ""; }} />
    </div>
  );
}

function MappingTable({ upload, targets, mapping, setMapping }: {
  upload: Upload; targets: MappingTarget[]; mapping: Record<string, string>; setMapping: (m: Record<string, string>) => void;
}) {
  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    Object.values(mapping).forEach((t) => { c[t] = (c[t] ?? 0) + 1; });
    return c;
  }, [mapping]);
  const singles = new Set(targets.filter((t) => t.single).map((t) => t.value));
  return (
    <TableWrap>
      <thead><tr><Th>Column in file</Th><Th>Sample values</Th><Th>Maps to</Th><Th>Detection</Th></tr></thead>
      <tbody>
        {upload.inspection.suggestions.map((s) => {
          const target = mapping[s.column];
          const conflict = singles.has(target) && counts[target] > 1;
          const changed = target !== s.target;
          return (
            <tr key={s.column} className={cn(s.needs_review && !changed && "bg-warn/[0.04]")}>
              <Td className="whitespace-nowrap font-medium text-fg">{s.column}<p className="text-[11.5px] font-normal text-muted">{formatPercent(s.filled_ratio)} filled</p></Td>
              <Td className="max-w-[260px]">
                <div className="space-y-0.5">{s.sample_values.length ? s.sample_values.map((v, i) => <p key={i} className="truncate text-[12.5px]" title={v}>{v}</p>) : <span className="text-muted">empty</span>}</div>
              </Td>
              <Td className="min-w-[230px]">
                <Select aria-label={`Field for column ${s.column}`} value={target} onChange={(e) => setMapping({ ...mapping, [s.column]: e.target.value })}
                  className={cn("h-9", conflict && "border-danger")}>
                  {targets.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
                </Select>
                {conflict && <p className="mt-1 text-[12px] text-danger">Only one column can be this field.</p>}
              </Td>
              <Td className="max-w-[300px]">
                {changed ? <Badge tone="info">Changed by you</Badge> : s.needs_review ? <Badge tone="warn">Please confirm</Badge> : <Badge tone="success">Confident</Badge>}
                <p className="mt-1.5 text-[12px] leading-relaxed text-muted">{s.reason}</p>
              </Td>
            </tr>
          );
        })}
      </tbody>
    </TableWrap>
  );
}

function ReportView({ report }: { report: ValidationReport }) {
  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-4">
        {[["Rows in file", report.total_rows], ["Valid courses", report.valid_records], ["Rejected rows", report.rejected_rows], ["Duplicate rows", report.duplicate_rows]].map(([l, v]) => (
          <div key={l} className="rounded-control border border-border/60 bg-surface/60 px-4 py-3">
            <p className="text-[12px] uppercase tracking-wider text-muted">{l}</p>
            <p className="num mt-1 text-xl font-semibold text-fg">{formatNumber(v as number)}</p>
          </div>
        ))}
      </div>
      {report.warnings.map((w) => <Alert key={w.type + (w.message)} tone="warn">{w.message}</Alert>)}
      {report.errors.length > 0 && (
        <details className="rounded-control border border-danger/30 bg-danger/[0.05] px-4 py-3">
          <summary className="cursor-pointer text-sm font-medium text-danger">{report.rejected_rows} rows were rejected</summary>
          <ul className="mt-2 max-h-48 space-y-1 overflow-y-auto text-[12.5px] text-fg-2">
            {report.errors.map((e, i) => <li key={i}>Row {e.row}: {e.issue}{e.value ? ` (${e.value})` : ""}</li>)}
          </ul>
        </details>
      )}
      {report.duplicates.length > 0 && (
        <details className="rounded-control border border-warn/30 bg-warn/[0.05] px-4 py-3">
          <summary className="cursor-pointer text-sm font-medium text-warn">Duplicate rows</summary>
          <ul className="mt-2 max-h-48 space-y-1 overflow-y-auto text-[12.5px] text-fg-2">
            {report.duplicates.map((d, i) => <li key={i}>Row {d.row}: {d.course_code} ({d.kind}, first seen {d.first_seen}) - {d.resolution}</li>)}
          </ul>
        </details>
      )}
      <div>
        <p className="mb-2 text-[12px] font-medium uppercase tracking-wider text-muted">Field coverage</p>
        <div className="grid gap-x-6 gap-y-2.5 sm:grid-cols-2">
          {Object.entries(report.field_coverage).map(([f, v]) => (
            <div key={f}>
              <div className="flex justify-between text-[13px]"><span className="capitalize text-fg-2">{f.replace(/_/g, " ")}</span>
                <span className="num text-fg">{report.fields_not_provided.includes(f) ? "not in file" : formatPercent(v)}</span></div>
              <ProgressBar value={v} tone={v < 0.5 ? "warn" : "success"} className="mt-1" />
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

function PreviewList({ rows }: { rows: NormalisedPreview[] }) {
  const [open, setOpen] = useState<string | null>(null);
  return (
    <TableWrap>
      <thead><tr><Th>Code</Th><Th>Title</Th><Th>Credits</Th><Th>Prerequisites (as stored)</Th><Th /></tr></thead>
      <tbody>
        {rows.map((r) => (
          <>
            <tr key={r.course_code}>
              <Td className="whitespace-nowrap font-medium text-fg">{r.course_code}</Td>
              <Td className="max-w-[260px]">{r.course_title ?? <span className="text-muted">-</span>}</Td>
              <Td>{r.credits ?? <span className="text-muted">-</span>}</Td>
              <Td className="max-w-[320px] text-[12.5px]">{r.prerequisites.length ? r.prerequisites.join(", ") : <span className="text-muted">none</span>}</Td>
              <Td><Button variant="ghost" size="sm" onClick={() => setOpen(open === r.course_code ? null : r.course_code)}>{open === r.course_code ? "Hide" : "Document"}</Button></Td>
            </tr>
            {open === r.course_code && (
              <tr key={r.course_code + "-doc"}><Td colSpan={5}><pre className="whitespace-pre-wrap rounded-control bg-bg/70 p-3 font-mono text-[12px] leading-relaxed text-fg-2">{r.document}</pre></Td></tr>
            )}
          </>
        ))}
      </tbody>
    </TableWrap>
  );
}

function UploadWizard({ onDone }: { onDone: () => void }) {
  const schema = useQuery({ queryKey: ["dataset-schema"], queryFn: api.datasetSchema });
  const [step, setStep] = useState<Step>("select");
  const [upload, setUpload] = useState<Upload | null>(null);
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [progress, setProgress] = useState(0);
  const [validation, setValidation] = useState<{ report: ValidationReport; preview: NormalisedPreview[]; can_commit: boolean } | null>(null);

  const uploadMut = useMutation({
    mutationFn: (file: File) => api.uploadDataset(file, setProgress),
    onSuccess: (u) => {
      setUpload(u);
      setMapping(Object.fromEntries(u.inspection.suggestions.map((s) => [s.column, s.target])));
      setStep("map");
    },
  });
  const validateMut = useMutation({
    mutationFn: () => api.validateUpload(upload!.id, mapping),
    onSuccess: (v) => { setValidation(v); setStep("review"); },
  });
  const commitMut = useMutation({ mutationFn: () => api.commitUpload(upload!.id), onSuccess: onDone });

  const reset = useCallback(() => {
    setStep("select"); setUpload(null); setValidation(null); setProgress(0); uploadMut.reset(); validateMut.reset(); commitMut.reset();
  }, [uploadMut, validateMut, commitMut]);

  if (schema.isLoading) return <Spinner />;
  if (schema.isError) return <Alert tone="danger">{errorMessage(schema.error)}</Alert>;
  const s = schema.data!;
  const steps: [Step, string][] = [["select", "Upload"], ["map", "Map columns"], ["review", "Validate and create version"]];

  return (
    <Card>
      <div className="flex flex-wrap items-center gap-2 border-b border-border/60 px-5 py-3.5">
        {steps.map(([key, label], i) => {
          const idx = steps.findIndex(([k]) => k === step);
          return (
            <span key={key} className="flex items-center gap-2 text-[13px]">
              {i > 0 && <span className="h-px w-6 bg-border" aria-hidden />}
              <span className={cn("flex h-6 w-6 items-center justify-center rounded-full border text-[12px] font-semibold",
                i < idx ? "border-accent bg-accent text-[#0d1512]" : i === idx ? "border-accent text-accent" : "border-border text-muted")}>{i + 1}</span>
              <span className={i === idx ? "font-medium text-fg" : "text-fg-2"}>{label}</span>
            </span>
          );
        })}
        {step !== "select" && <Button variant="ghost" size="sm" className="ml-auto" onClick={reset}>Start over</Button>}
      </div>
      <CardBody className="space-y-4">
        {step === "select" && (
          <>
            {uploadMut.isError && <Alert tone="danger" title="The file was not accepted">{errorMessage(uploadMut.error)}</Alert>}
            <Dropzone onFile={(f) => { setProgress(0); uploadMut.mutate(f); }} accept={s.supported_extensions} maxMb={s.max_upload_size_mb} busy={uploadMut.isPending} progress={progress} />
            <p className="text-[12.5px] leading-relaxed text-muted">Uploading only reads the file. Nothing changes for students until you validate, build the index and publish a version.</p>
          </>
        )}

        {step === "map" && upload && (
          <>
            <div className="flex flex-wrap items-center gap-x-5 gap-y-1 text-[13px] text-fg-2">
              <span className="font-medium text-fg">{upload.filename}</span>
              <span>{upload.file_format.toUpperCase()}</span><span>{formatBytes(upload.file_size)}</span><span>{formatNumber(upload.row_count)} rows</span>
            </div>
            {upload.inspection.notes.map((n) => <Alert key={n} tone="info">{n}</Alert>)}
            {upload.inspection.needs_review
              ? <Alert tone="warn" title="Some columns need your confirmation">Automatic detection was not certain for the highlighted columns. Check each one and choose the right field before validating.</Alert>
              : <Alert tone="success">All columns were detected with high confidence. Check the mapping and continue.</Alert>}
            <Card className="overflow-hidden bg-surface/40"><MappingTable upload={upload} targets={s.targets} mapping={mapping} setMapping={setMapping} /></Card>
            <details className="rounded-control border border-border/60 px-4 py-3">
              <summary className="cursor-pointer text-sm font-medium text-fg">Raw preview (first rows of the file)</summary>
              <div className="mt-3 overflow-x-auto">
                <table className="min-w-max text-[12px]">
                  <thead><tr>{upload.inspection.columns.map((c) => <th key={c} className="border-b border-border px-2.5 py-1.5 text-left font-medium text-muted">{c}</th>)}</tr></thead>
                  <tbody>{upload.inspection.preview.map((r, i) => (
                    <tr key={i}>{upload.inspection.columns.map((c) => <td key={c} className="max-w-[220px] truncate border-b border-border/40 px-2.5 py-1.5 text-fg-2">{r[c] ?? ""}</td>)}</tr>
                  ))}</tbody>
                </table>
              </div>
            </details>
            {validateMut.isError && <Alert tone="danger">{errorMessage(validateMut.error)}</Alert>}
            <div className="flex justify-end"><Button loading={validateMut.isPending} onClick={() => validateMut.mutate()}>Validate with this mapping</Button></div>
          </>
        )}

        {step === "review" && validation && (
          <>
            <div className="flex items-center gap-3"><StatusBadge status={validation.report.status} /><span className="text-sm text-fg-2">Validation finished. Review the result before creating a version.</span></div>
            <ReportView report={validation.report} />
            {validation.preview.length > 0 && (
              <div>
                <p className="mb-2 text-[12px] font-medium uppercase tracking-wider text-muted">Normalised preview</p>
                <Card className="overflow-hidden bg-surface/40"><PreviewList rows={validation.preview} /></Card>
              </div>
            )}
            {commitMut.isError && <Alert tone="danger">{errorMessage(commitMut.error)}</Alert>}
            <div className="flex flex-wrap items-center justify-end gap-3">
              <Button variant="secondary" onClick={() => setStep("map")}>Change mapping</Button>
              <Button disabled={!validation.can_commit} loading={commitMut.isPending} onClick={() => commitMut.mutate()}>Create version and build index</Button>
            </div>
            <p className="text-right text-[12.5px] text-muted">The new version is indexed in the background. You publish it from the version list once indexing is verified.</p>
          </>
        )}
      </CardBody>
    </Card>
  );
}

/* --------------------------------------------------------- Version list */

function VersionRow({ v, onAction }: { v: DatasetVersion; onAction: (kind: "publish" | "rollback" | "reindex" | "delete", v: DatasetVersion) => void }) {
  const idx = v.index_status ?? {};
  const indexing = v.publication_status === "indexing";
  const toEmbed = idx.to_embed ?? idx.total ?? v.course_count;
  return (
    <tr className={cn(v.is_published && "bg-accent/[0.04]")}>
      <Td className="whitespace-nowrap font-semibold text-fg">v{v.version_number}</Td>
      <Td className="max-w-[220px]"><p className="truncate text-fg" title={v.source_filename}>{v.source_filename}</p><p className="text-[12px] text-muted">{formatDate(v.upload_timestamp)}</p></Td>
      <Td className="num">{formatNumber(v.course_count)}</Td>
      <Td><StatusBadge status={v.validation_status} /></Td>
      <Td className="min-w-[180px]">
        <StatusBadge status={v.publication_status} />
        {indexing && (
          <div className="mt-2">
            <ProgressBar value={toEmbed ? (idx.embedded ?? 0) / toEmbed : 0} tone="warn" />
            <p className="num mt-1 text-[12px] text-muted">{idx.stage === "queued" ? "Queued" : `${formatNumber(idx.embedded ?? 0)} / ${formatNumber(toEmbed)} embedded`}{idx.reused ? `, ${formatNumber(idx.reused)} reused` : ""}</p>
          </div>
        )}
        {v.publication_status === "failed" && idx.error && <p className="mt-1.5 max-w-[260px] text-[12px] text-danger">{idx.error}</p>}
        {!indexing && idx.seconds != null && <p className="num mt-1 text-[12px] text-muted">{formatNumber(idx.embedded ?? 0)} embedded, {formatNumber(idx.reused ?? 0)} reused, {idx.seconds}s</p>}
      </Td>
      <Td className="whitespace-nowrap text-right">
        <div className="flex justify-end gap-1.5">
          {v.is_published ? <Badge tone="success" dot>Live</Badge> : (
            <>
              {v.publication_status === "indexed" && <Button size="sm" onClick={() => onAction("publish", v)}>Publish</Button>}
              {v.publication_status === "archived" && <Button size="sm" variant="outline" onClick={() => onAction("rollback", v)}><RotateCcw className="h-3.5 w-3.5" />Restore</Button>}
              {(v.publication_status === "failed" || v.publication_status === "archived" || v.publication_status === "indexed") &&
                <Button size="sm" variant="ghost" onClick={() => onAction("reindex", v)}>Re-index</Button>}
              {!indexing && <Button size="icon" variant="ghost" aria-label={`Delete version ${v.version_number}`} onClick={() => onAction("delete", v)}><Trash2 className="h-4 w-4" /></Button>}
            </>
          )}
        </div>
      </Td>
    </tr>
  );
}

const ACTION_COPY = {
  publish: { title: "Publish this version?", button: "Publish", body: "Students will immediately get answers from this version. The current version is kept and can be restored." },
  rollback: { title: "Restore this version?", button: "Restore version", body: "This earlier version becomes the live catalog again. The current version is kept and can be restored later." },
  reindex: { title: "Re-index this version?", button: "Re-index", body: "The retrieval index for this version is rebuilt. Unchanged documents reuse their stored embeddings." },
  delete: { title: "Delete this version?", button: "Delete version", body: "The version, its course records and its vectors are removed permanently. This cannot be undone." },
} as const;

export default function Datasets() {
  const queryClient = useQueryClient();
  const [showWizard, setShowWizard] = useState(false);
  const [pending, setPending] = useState<{ kind: keyof typeof ACTION_COPY; v: DatasetVersion } | null>(null);
  const [notice, setNotice] = useState<{ tone: "success" | "warn"; text: string } | null>(null);
  const versions = useQuery({
    queryKey: ["dataset-versions"], queryFn: api.versions,
    refetchInterval: (q) => (q.state.data?.some((v) => v.publication_status === "indexing") ? 2500 : false),
  });

  const action = useMutation({
    mutationFn: async ({ kind, v }: { kind: keyof typeof ACTION_COPY; v: DatasetVersion }) => {
      if (kind === "publish" || kind === "rollback") return api.publishVersion(v.id);
      if (kind === "reindex") return api.reindexVersion(v.id);
      return api.deleteVersion(v.id);
    },
    onSuccess: (res, { kind, v }) => {
      setPending(null);
      const r = res as { adapter_outdated?: boolean } | undefined;
      if (kind === "publish" || kind === "rollback") {
        setNotice({ tone: r?.adapter_outdated ? "warn" : "success", text: `Version ${v.version_number} is now live.` +
          (r?.adapter_outdated ? " The active LoRA adapter was trained on a different version and is now marked outdated." : "") });
      } else if (kind === "delete") setNotice({ tone: "success", text: `Version ${v.version_number} was deleted.` });
      else setNotice({ tone: "success", text: `Re-indexing version ${v.version_number}.` });
      void queryClient.invalidateQueries();
    },
  });

  return (
    <>
      <PageHeader title="Datasets" description="Upload your catalog, confirm how its columns map, and publish verified versions. Earlier versions stay available for rollback."
        actions={!showWizard && <Button onClick={() => setShowWizard(true)}><UploadCloud className="h-4 w-4" />New upload</Button>} />
      {notice && <Alert tone={notice.tone} className="mb-5">{notice.text}</Alert>}
      {showWizard && (
        <div className="mb-6">
          <UploadWizard onDone={() => {
            setShowWizard(false);
            setNotice({ tone: "success", text: "Version created. Its retrieval index is being built; publish it once it shows as indexed." });
            void queryClient.invalidateQueries({ queryKey: ["dataset-versions"] });
          }} />
          <div className="mt-2 text-right"><Button variant="ghost" size="sm" onClick={() => setShowWizard(false)}>Cancel upload</Button></div>
        </div>
      )}

      <Card>
        <CardHeader title="Version history" description="Only a version whose index has been built and verified can be published." />
        <CardBody className="px-0 pb-2">
          {versions.isLoading ? <Spinner /> : versions.isError ? <div className="px-5"><Alert tone="danger">{errorMessage(versions.error)}</Alert></div>
            : versions.data!.length === 0 ? (
              <EmptyState icon={<UploadCloud className="h-5 w-5" />} title="No dataset versions yet" description="Upload a CSV, Excel, JSON or PDF catalog to create the first version."
                action={!showWizard && <Button variant="secondary" onClick={() => setShowWizard(true)}>Upload a dataset</Button>} />
            ) : (
              <TableWrap>
                <thead><tr><Th>Version</Th><Th>Source file</Th><Th>Courses</Th><Th>Validation</Th><Th>Index / publication</Th><Th className="text-right">Actions</Th></tr></thead>
                <tbody>{versions.data!.map((v) => <VersionRow key={v.id} v={v} onAction={(kind, ver) => { action.reset(); setPending({ kind, v: ver }); }} />)}</tbody>
              </TableWrap>
            )}
        </CardBody>
      </Card>

      <Modal open={Boolean(pending)} onClose={() => setPending(null)} title={pending ? ACTION_COPY[pending.kind].title : ""}
        footer={pending && <><Button variant="secondary" onClick={() => setPending(null)}>Cancel</Button>
          <Button variant={pending.kind === "delete" ? "danger" : "primary"} loading={action.isPending} onClick={() => action.mutate(pending)}>{ACTION_COPY[pending.kind].button}</Button></>}>
        {pending && (
          <div className="space-y-3 text-sm leading-relaxed text-fg-2">
            <p className="flex items-center gap-2 text-fg">
              {pending.kind === "delete" ? <AlertTriangle className="h-4 w-4 text-danger" /> : <CheckCircle2 className="h-4 w-4 text-accent" />}
              Version {pending.v.version_number} - {pending.v.source_filename} ({formatNumber(pending.v.course_count)} courses)
            </p>
            <p>{ACTION_COPY[pending.kind].body}</p>
            {action.isError && <Alert tone="danger">{errorMessage(action.error)}</Alert>}
          </div>
        )}
      </Modal>
    </>
  );
}
