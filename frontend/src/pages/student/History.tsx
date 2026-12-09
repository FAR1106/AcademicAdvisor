import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { MessageSquare, Search, Trash2 } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { ARCH_LABELS } from "@/components/ArchitectureCards";
import { Alert, Badge, Button, Card, EmptyState, Input, Modal, PageHeader, Spinner } from "@/components/ui";
import { errorMessage, formatDate } from "@/lib/utils";
import { api } from "@/services/api";
import type { ChatSessionSummary } from "@/types";

export default function History({ basePath }: { basePath: string }) {
  const queryClient = useQueryClient();
  const [filter, setFilter] = useState("");
  const [toDelete, setToDelete] = useState<ChatSessionSummary | null>(null);
  const sessions = useQuery({ queryKey: ["chat-sessions"], queryFn: api.sessions });
  const remove = useMutation({
    mutationFn: (id: number) => api.deleteSession(id),
    onSuccess: () => { setToDelete(null); void queryClient.invalidateQueries({ queryKey: ["chat-sessions"] }); void queryClient.invalidateQueries({ queryKey: ["catalog-summary"] }); },
  });
  const shown = sessions.data?.filter((s) => s.title.toLowerCase().includes(filter.toLowerCase())) ?? [];

  return (
    <>
      <PageHeader title="Conversations" description="Your past advising conversations. Open one to continue it."
        actions={<Link to={`${basePath}/chat`}><Button><MessageSquare className="h-4 w-4" />New conversation</Button></Link>} />
      <div className="relative mb-4 max-w-md">
        <Search className="pointer-events-none absolute left-3 top-3 h-4 w-4 text-muted" aria-hidden />
        <Input aria-label="Filter conversations" placeholder="Filter by title" value={filter} onChange={(e) => setFilter(e.target.value)} className="pl-9" />
      </div>
      <Card>
        {sessions.isLoading ? <Spinner /> : sessions.isError ? <div className="p-5"><Alert tone="danger">{errorMessage(sessions.error)}</Alert></div>
          : shown.length === 0 ? (
            <EmptyState icon={<MessageSquare className="h-5 w-5" />} title={sessions.data?.length ? "No conversation matches" : "No conversations yet"}
              description={sessions.data?.length ? undefined : "Questions you ask in the advising chat are saved here."} />
          ) : (
            <ul className="divide-y divide-border/50">
              {shown.map((s) => (
                <li key={s.id} className="flex items-center gap-3 px-5 py-3.5 transition-colors hover:bg-elevated/20">
                  <Link to={`${basePath}/chat/${s.id}`} className="min-w-0 flex-1">
                    <p className="truncate text-sm font-medium text-fg hover:text-accent">{s.title}</p>
                    <p className="mt-0.5 text-[12.5px] text-muted">Last updated {formatDate(s.updated_at)}</p>
                  </Link>
                  <Badge>{ARCH_LABELS[s.architecture]}</Badge>
                  <Button variant="ghost" size="icon" aria-label={`Delete conversation ${s.title}`} onClick={() => setToDelete(s)}><Trash2 className="h-4 w-4" /></Button>
                </li>
              ))}
            </ul>
          )}
      </Card>
      <Modal open={Boolean(toDelete)} onClose={() => setToDelete(null)} title="Delete this conversation?"
        footer={<><Button variant="secondary" onClick={() => setToDelete(null)}>Keep it</Button>
          <Button variant="danger" loading={remove.isPending} onClick={() => toDelete && remove.mutate(toDelete.id)}>Delete conversation</Button></>}>
        <p className="text-sm leading-relaxed text-fg-2">"{toDelete?.title}" and its messages will be removed permanently.</p>
        {remove.isError && <Alert tone="danger" className="mt-3">{errorMessage(remove.error)}</Alert>}
      </Modal>
    </>
  );
}
