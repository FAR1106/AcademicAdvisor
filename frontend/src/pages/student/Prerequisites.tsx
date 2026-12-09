import { useQuery } from "@tanstack/react-query";
import { ArrowRight, GitBranch, HelpCircle, Search } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Alert, Badge, Button, Card, CardBody, CardHeader, EmptyState, Input, PageHeader, Spinner } from "@/components/ui";
import { useBasePath } from "@/hooks/useBasePath";
import { cn, errorMessage } from "@/lib/utils";
import { api, type RequisiteView } from "@/services/api";

function CourseChip({ code, to, muted }: { code: string; to?: string; muted?: boolean }) {
  const cls = cn("inline-flex items-center rounded-full border px-3 py-1 text-[13px] font-medium transition-colors",
    muted ? "border-border/60 text-muted" : "border-border bg-surface text-fg hover:border-accent/60 hover:text-accent");
  return to ? <Link to={to} className={cls}>{code}</Link> : <span className={cls} title="Not a course in this catalog">{code}</span>;
}

function Requisites({ title, view, text, base }: { title: string; view: RequisiteView; text: string | null; base: string }) {
  const link = (code: string, inCatalog: boolean) => (inCatalog ? `${base}/prerequisites/${encodeURIComponent(code)}` : undefined);
  const inCatalog = Object.fromEntries(view.items.map((i) => [i.course_code, i.in_catalog]));
  return (
    <Card>
      <CardHeader title={title} action={view.structure === "unspecified" ? <Badge tone="warn">Relationship not stated</Badge>
        : view.structure === "structured" ? <Badge tone="success">Structured</Badge> : null} />
      <CardBody className="pt-3">
        {view.structure === "none" ? (
          <p className="text-sm text-fg-2">{text ? text : "None listed in the catalog."}</p>
        ) : view.structure === "unspecified" ? (
          <>
            <div className="flex flex-wrap gap-2">{view.items.map((i) => <CourseChip key={i.course_code} code={i.course_code} to={link(i.course_code, i.in_catalog)} muted={!i.in_catalog} />)}</div>
            <p className="mt-3.5 flex items-start gap-2 text-[13px] leading-relaxed text-fg-2">
              <HelpCircle className="mt-0.5 h-4 w-4 shrink-0 text-warn" aria-hidden />
              The dataset lists these courses without saying whether all are required or whether some are alternatives. Check with your advisor.
            </p>
          </>
        ) : (
          <ol className="space-y-2.5">
            {view.groups.map((g, n) => (
              <li key={g.group_id} className="flex flex-wrap items-center gap-2">
                <span className="w-[88px] shrink-0 text-[12px] font-medium uppercase tracking-wider text-muted">
                  {n > 0 && "and "}{g.type === "one_of" ? "one of" : "required"}
                </span>
                {g.courses.map((code) => <CourseChip key={code} code={code} to={link(code, inCatalog[code])} muted={!inCatalog[code]} />)}
              </li>
            ))}
          </ol>
        )}
        {text && view.structure !== "none" && <p className="mt-4 border-t border-border/50 pt-3 text-[12.5px] text-muted">Source text: {text}</p>}
      </CardBody>
    </Card>
  );
}

export default function Prerequisites() {
  const base = useBasePath();
  const navigate = useNavigate();
  const { code } = useParams();
  const [query, setQuery] = useState(code ?? "");
  const detail = useQuery({ queryKey: ["course", code], queryFn: () => api.course(code!), enabled: Boolean(code), retry: false });

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (query.trim()) navigate(`${base}/prerequisites/${encodeURIComponent(query.trim())}`);
  };
  const c = detail.data;

  return (
    <>
      <PageHeader title="Prerequisite viewer" description="Look up a course to see what it requires and which courses list it as a prerequisite." />
      <form onSubmit={onSubmit} className="mb-6 flex max-w-xl gap-2">
        <div className="relative flex-1">
          <Search className="pointer-events-none absolute left-3 top-3 h-4 w-4 text-muted" aria-hidden />
          <Input aria-label="Course code" placeholder="Enter a course code" value={query} onChange={(e) => setQuery(e.target.value)} className="pl-9" />
        </div>
        <Button type="submit" disabled={!query.trim()}>View</Button>
      </form>

      {!code ? (
        <Card><EmptyState icon={<GitBranch className="h-5 w-5" />} title="Enter a course code" description="Or pick a course from the course explorer." /></Card>
      ) : detail.isLoading ? <Spinner /> : detail.isError ? (
        <Alert tone={(detail.error as { response?: { status?: number } })?.response?.status === 404 ? "warn" : "danger"}
          title={(detail.error as { response?: { status?: number } })?.response?.status === 404 ? "Not in the active catalog" : undefined}>
          {errorMessage(detail.error)}
        </Alert>
      ) : c && (
        <div className="space-y-5 animate-fade-in">
          <Card>
            <CardBody>
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <p className="text-[13px] font-medium text-accent">{c.course_code}</p>
                  <h2 className="mt-1 text-xl font-semibold tracking-tight">{c.course_title ?? <span className="text-fg-2">Title not provided</span>}</h2>
                </div>
                <Link to={`${base}/chat`}><Button variant="secondary" size="sm">Ask about this course<ArrowRight className="h-3.5 w-3.5" /></Button></Link>
              </div>
              <dl className="mt-4 grid gap-x-8 gap-y-3 text-sm sm:grid-cols-3">
                {[["Credits", c.credits], ["Department", c.department], ["Academic period", c.academic_period]].map(([label, value]) => (
                  <div key={label}><dt className="text-[12px] uppercase tracking-wider text-muted">{label}</dt>
                    <dd className={cn("mt-0.5", value ? "text-fg" : "text-muted")}>{value ?? "Not provided"}</dd></div>
                ))}
              </dl>
              {c.description && <p className="mt-4 border-t border-border/50 pt-4 text-[14.5px] leading-relaxed text-fg-2">{c.description}</p>}
              {c.missing_fields.length > 0 && (
                <p className="mt-4 text-[12.5px] text-muted">Not provided in the dataset for this course: {c.missing_fields.join(", ")}.</p>
              )}
            </CardBody>
          </Card>

          <div className="grid gap-5 lg:grid-cols-2">
            <Requisites title="Prerequisites" view={c.prerequisites} text={c.prerequisite_text} base={base} />
            <Requisites title="Corequisites" view={c.corequisites} text={c.corequisite_text} base={base} />
          </div>

          <Card>
            <CardHeader title="Listed as a prerequisite for" description={c.required_by.length ? `${c.required_by.length} ${c.required_by.length === 1 ? "course" : "courses"}` : undefined} />
            <CardBody className="pt-3">
              {c.required_by.length === 0 ? <p className="text-sm text-fg-2">No course in the catalog lists {c.course_code} as a prerequisite.</p> : (
                <div className="flex flex-wrap gap-2">
                  {c.required_by.map((r) => <CourseChip key={r.course_code} code={r.course_code} to={`${base}/prerequisites/${encodeURIComponent(r.course_code)}`} />)}
                </div>
              )}
            </CardBody>
          </Card>

          {Object.keys(c.extra).length > 0 && (
            <Card>
              <CardHeader title="Additional information" description="Other columns from the uploaded dataset." />
              <CardBody className="pt-3">
                <dl className="space-y-2.5 text-sm">
                  {Object.entries(c.extra).map(([k, v]) => (
                    <div key={k} className="grid gap-1 sm:grid-cols-[200px_1fr]"><dt className="text-muted">{k}</dt><dd className="text-fg-2">{v}</dd></div>
                  ))}
                </dl>
              </CardBody>
            </Card>
          )}
          <p className="text-[12px] text-muted">Source: dataset {c.source_record}.</p>
        </div>
      )}
    </>
  );
}
