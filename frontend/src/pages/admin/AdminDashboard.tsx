import { useQuery } from "@tanstack/react-query";
import { BookOpen, Database, MessagesSquare, Upload, Users } from "lucide-react";
import { Link } from "react-router-dom";
import { ActivityList } from "@/components/ActivityList";
import { ARCH_ICONS } from "@/components/ArchitectureCards";
import { Alert, Button, Card, CardBody, CardHeader, PageHeader, Spinner, Stat, StatusBadge } from "@/components/ui";
import { errorMessage, formatDate, formatNumber } from "@/lib/utils";
import { api } from "@/services/api";

export default function AdminDashboard() {
  const q = useQuery({ queryKey: ["admin-dashboard"], queryFn: api.adminDashboard, refetchInterval: 20_000 });
  if (q.isLoading) return <Spinner />;
  if (q.isError) return <Alert tone="danger">{errorMessage(q.error)}</Alert>;
  const d = q.data!;
  const adapter = d.active_adapter;

  return (
    <>
      <PageHeader title="Administration" description={`${d.institution.name} - students, catalog data and model status.`}
        actions={<Link to="/admin/datasets"><Button><Upload className="h-4 w-4" />Upload dataset</Button></Link>} />

      {!d.dataset.published_version_number && (
        <Alert tone="warn" title="No dataset is published" className="mb-5">
          Students cannot get catalog answers until you upload, validate and publish a dataset.
        </Alert>
      )}
      {!d.ollama.reachable && <Alert tone="danger" title="Ollama is not reachable" className="mb-5">The model server did not respond. Answers cannot be generated until it is running.</Alert>}

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label="Students" value={formatNumber(d.students.total)} icon={<Users className="h-4 w-4" />} sub={`${formatNumber(d.students.active)} active`} />
        <Stat label="Courses" value={formatNumber(d.dataset.course_count)} icon={<BookOpen className="h-4 w-4" />}
          sub={d.dataset.published_version_number ? `Dataset version ${d.dataset.published_version_number}` : "Nothing published"} />
        <Stat label="Questions asked" value={formatNumber(d.questions_asked)} icon={<MessagesSquare className="h-4 w-4" />} sub="All students, all time" />
        <Stat label="Retrieval index" icon={<Database className="h-4 w-4" />} tone={d.index.status === "ready" ? "success" : "warn"}
          value={<span className="text-xl capitalize">{d.index.status.replace(/_/g, " ")}</span>}
          sub={d.index.expected ? `${formatNumber(d.index.vectors)} of ${formatNumber(d.index.expected)} vectors` : "No vectors"} />
      </div>

      <div className="mt-5 grid gap-5 lg:grid-cols-2">
        <Card>
          <CardHeader title="Dataset" action={<Link to="/admin/datasets" className="text-[13px] text-accent hover:text-accent-hover">Manage</Link>} />
          <CardBody className="pt-3">
            <dl className="space-y-3 text-sm">
              <Row label="Published version">{d.dataset.published_version_number ? `Version ${d.dataset.published_version_number}` : <span className="text-muted">None</span>}</Row>
              <Row label="Validation status"><StatusBadge status={d.dataset.validation_status ?? undefined} /></Row>
              <Row label="Published">{formatDate(d.dataset.published_at)}</Row>
              <Row label="Last upload">
                {d.dataset.last_upload ? (
                  <span className="flex flex-wrap items-center justify-end gap-2">
                    <span className="max-w-[200px] truncate" title={d.dataset.last_upload.filename}>{d.dataset.last_upload.filename}</span>
                    <StatusBadge status={d.dataset.last_upload.publication_status} />
                  </span>
                ) : <span className="text-muted">No uploads yet</span>}
              </Row>
              {d.dataset.last_upload && <Row label="Uploaded">{formatDate(d.dataset.last_upload.uploaded_at)}</Row>}
            </dl>
          </CardBody>
        </Card>

        <Card>
          <CardHeader title="Model status" action={<Link to="/admin/models" className="text-[13px] text-accent hover:text-accent-hover">Details</Link>} />
          <CardBody className="pt-3">
            <ul className="space-y-2.5">
              {d.architectures.map((a) => (
                <li key={a.key} className="flex items-center justify-between gap-3 text-sm">
                  <span className="flex min-w-0 items-center gap-2.5">
                    <span className="text-fg-2">{ARCH_ICONS[a.key]}</span>
                    <span className="font-medium text-fg">{a.label}</span>
                    {!a.available && <span className="truncate text-[12.5px] text-muted">{a.unavailable_reason}</span>}
                  </span>
                  <StatusBadge status={a.available ? "ready" : "pending"} label={a.available ? "Available" : "Unavailable"} />
                </li>
              ))}
            </ul>
            <div className="mt-4 border-t border-border/50 pt-3.5">
              <Row label="Adapter freshness">
                {adapter ? (
                  <span className="flex items-center gap-2">
                    <span className="text-fg-2">v{adapter.version_number}, trained on dataset v{adapter.trained_dataset_version_number ?? "?"}</span>
                    <StatusBadge status={adapter.freshness} />
                  </span>
                ) : <span className="text-muted">No adapter trained</span>}
              </Row>
              {adapter?.freshness === "outdated" && (
                <p className="mt-2 text-[12.5px] leading-relaxed text-warn">The catalog changed after this adapter was trained. Retrain it so PEFT-LoRA answers match the published data.</p>
              )}
            </div>
          </CardBody>
        </Card>
      </div>

      <Card className="mt-5">
        <CardHeader title="Recent administrative activity" />
        <CardBody className="pt-3"><ActivityList entries={d.recent_activity} /></CardBody>
      </Card>
    </>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return <div className="flex items-center justify-between gap-4"><dt className="shrink-0 text-muted">{label}</dt><dd className="min-w-0 text-right text-fg">{children}</dd></div>;
}
