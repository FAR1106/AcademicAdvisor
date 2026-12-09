import { useQuery } from "@tanstack/react-query";
import { ArrowRight, BookOpen, GitBranch, MessageSquare, MessagesSquare } from "lucide-react";
import { Link } from "react-router-dom";
import { ARCH_LABELS } from "@/components/ArchitectureCards";
import { Alert, Button, Card, CardBody, CardHeader, EmptyState, PageHeader, Spinner, Stat } from "@/components/ui";
import { useAuth } from "@/contexts/AuthContext";
import { errorMessage, formatDate, formatNumber } from "@/lib/utils";
import { api } from "@/services/api";
import type { ArchitectureKey } from "@/types";

export default function StudentDashboard() {
  const { user } = useAuth();
  const summary = useQuery({ queryKey: ["catalog-summary"], queryFn: api.catalogSummary });
  const status = useQuery({ queryKey: ["model-status"], queryFn: api.modelStatus });

  if (summary.isLoading) return <Spinner />;
  if (summary.isError) return <Alert tone="danger">{errorMessage(summary.error)}</Alert>;
  const s = summary.data!;
  const available = status.data?.architectures.filter((a) => a.available) ?? [];

  return (
    <>
      <PageHeader title={`Welcome, ${user?.full_name.split(" ")[0]}`} description={`Your advising workspace for ${s.institution.name}.`}
        actions={<Link to="/app/chat"><Button><MessageSquare className="h-4 w-4" />Ask a question</Button></Link>} />

      {!s.dataset.available && (
        <Alert tone="warn" title="The course catalog is not published yet" className="mb-5">
          Your college has not published a dataset, so catalog answers and the course explorer are unavailable for now.
        </Alert>
      )}

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Stat label="Courses in catalog" value={formatNumber(s.dataset.course_count)} icon={<BookOpen className="h-4 w-4" />}
          sub={s.dataset.version_number ? `Dataset version ${s.dataset.version_number}` : "No dataset"} />
        <Stat label="Catalog updated" value={<span className="text-xl">{formatDate(s.dataset.published_at, false)}</span>} sub="Date the active version was published" />
        <Stat label="Conversations" value={formatNumber(s.conversation_count)} icon={<MessagesSquare className="h-4 w-4" />} sub={`${formatNumber(s.question_count)} questions asked`} />
        <Stat label="Architectures ready" value={status.isLoading ? "-" : `${available.length} / 4`} tone={available.length ? "success" : "warn"}
          sub={status.isLoading ? "Checking models" : status.isError ? "Status unavailable" : available.map((a) => a.label).join(", ") || "None available"} />
      </div>

      <div className="mt-5 grid gap-5 lg:grid-cols-[1.4fr_1fr]">
        <Card>
          <CardHeader title="Recent conversations" action={<Link to="/app/history" className="text-[13px] text-accent hover:text-accent-hover">View all</Link>} />
          <CardBody className="pt-3">
            {s.recent_sessions.length === 0 ? (
              <EmptyState icon={<MessageSquare className="h-5 w-5" />} title="No conversations yet" description="Ask your first question to see it here."
                action={<Link to="/app/chat"><Button variant="secondary" size="sm">Open the chat</Button></Link>} />
            ) : (
              <ul className="divide-y divide-border/50">
                {s.recent_sessions.map((c) => (
                  <li key={c.id}>
                    <Link to={`/app/chat/${c.id}`} className="group flex items-center justify-between gap-4 py-3">
                      <div className="min-w-0">
                        <p className="truncate text-sm text-fg group-hover:text-accent">{c.title}</p>
                        <p className="mt-0.5 text-[12.5px] text-muted">{ARCH_LABELS[c.architecture as ArchitectureKey]} - {formatDate(c.updated_at)}</p>
                      </div>
                      <ArrowRight className="h-4 w-4 shrink-0 text-muted group-hover:text-accent" aria-hidden />
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </CardBody>
        </Card>

        <Card>
          <CardHeader title="Explore the catalog" description="Browse without asking the assistant." />
          <CardBody className="space-y-2.5 pt-3">
            {[{ to: "/app/courses", icon: <BookOpen className="h-4 w-4" />, title: "Course explorer", text: "Search every course in the active catalog." },
              { to: "/app/prerequisites", icon: <GitBranch className="h-4 w-4" />, title: "Prerequisite viewer", text: "See what a course needs and what it unlocks." }].map((l) => (
              <Link key={l.to} to={l.to} className="flex items-start gap-3 rounded-control border border-border/60 bg-surface/60 p-3.5 transition-colors hover:border-accent/50">
                <span className="mt-0.5 text-accent">{l.icon}</span>
                <span><span className="block text-sm font-medium text-fg">{l.title}</span><span className="text-[13px] text-fg-2">{l.text}</span></span>
              </Link>
            ))}
          </CardBody>
        </Card>
      </div>
    </>
  );
}
