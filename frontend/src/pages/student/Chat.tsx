import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowUp, MessageSquarePlus, PanelLeft, Square } from "lucide-react";
import { useCallback, useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ArchitectureCards, ARCH_LABELS } from "@/components/ArchitectureCards";
import { ChatMessageView } from "@/components/ChatMessageView";
import { Alert, Button, Spinner } from "@/components/ui";
import { useBasePath } from "@/hooks/useBasePath";
import { useChatStream } from "@/hooks/useChatStream";
import { useAuth } from "@/contexts/AuthContext";
import { cn, errorMessage, formatDate } from "@/lib/utils";
import { api } from "@/services/api";
import type { ArchitectureKey } from "@/types";

// Only a choice the user made is remembered; otherwise the college's default architecture is used.
// Remembered per account: on a shared computer one person's choice must not carry over to the next account.
const archKey = (userId: number | undefined) => `academicadvisor.architecture.chosen.${userId ?? "anon"}`;

export default function Chat() {
  const base = useBasePath();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { sessionId: sessionParam } = useParams();
  const routeSessionId = sessionParam ? Number(sessionParam) : null;
  const [sessionId, setSessionId] = useState<number | null>(routeSessionId);
  const { user } = useAuth();
  const [architecture, setArchitecture] = useState<ArchitectureKey | null>(() => {
    try {
      localStorage.removeItem("academicadvisor.architecture");
      localStorage.removeItem("academicadvisor.architecture.chosen"); // older key shared by every account
      return localStorage.getItem(archKey(user?.id)) as ArchitectureKey | null;
    } catch { return null; }
  });
  const [draft, setDraft] = useState("");
  const [showList, setShowList] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const ownedSession = useRef<number | null>(null); // a session created in this view: do not reload it from the server
  const scroller = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);

  const status = useQuery({ queryKey: ["model-status"], queryFn: api.modelStatus, refetchInterval: 30_000 });
  const sessions = useQuery({ queryKey: ["chat-sessions"], queryFn: api.sessions });
  // Example questions come from this college's own published catalog, so they always name real courses.
  const catalog = useQuery({ queryKey: ["catalog-summary"], queryFn: api.catalogSummary, retry: false });
  const suggestions = catalog.data?.suggested_questions ?? [];

  const onSession = useCallback((id: number) => {
    ownedSession.current = id;
    setSessionId(id);
    navigate(`${base}/chat/${id}`, { replace: true });
  }, [base, navigate]);
  const onFinished = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: ["chat-sessions"] });
    void queryClient.invalidateQueries({ queryKey: ["catalog-summary"] });
  }, [queryClient]);
  const { messages, setMessages, busy, send, stop } = useChatStream({ onSession, onFinished });

  // Pick a usable architecture once the status is known.
  useEffect(() => {
    if (!status.data) return;
    const available = status.data.architectures.filter((a) => a.available).map((a) => a.key);
    if (architecture && available.includes(architecture)) return;
    const fallback = available.includes(status.data.default_architecture) ? status.data.default_architecture : available[0] ?? null;
    if (fallback !== architecture) setArchitecture(fallback);
  }, [status.data, architecture]);


  // Load a conversation when the route points at one that was not created in this view.
  useEffect(() => {
    setLoadError(null);
    if (routeSessionId === null) {
      if (!busy) { setSessionId(null); setMessages([]); ownedSession.current = null; }
      return;
    }
    if (ownedSession.current === routeSessionId) return;
    let cancelled = false;
    api.session(routeSessionId).then((s) => {
      if (cancelled) return;
      setSessionId(s.id);
      setMessages(s.messages);
    }).catch((e) => !cancelled && setLoadError(errorMessage(e, "Could not load this conversation.")));
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [routeSessionId]);

  useEffect(() => {
    const el = scroller.current;
    if (el) el.scrollTo({ top: el.scrollHeight });
  }, [messages]);

  const submit = (text: string) => {
    const question = text.trim();
    if (!question || busy || !architecture) return;
    setDraft("");
    void send(question, architecture, sessionId);
  };
  const onSubmit = (e: FormEvent) => { e.preventDefault(); submit(draft); };
  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); submit(draft); }
  };
  const newChat = () => {
    ownedSession.current = null;
    setSessionId(null);
    setMessages([]);
    navigate(`${base}/chat`);
    inputRef.current?.focus();
  };

  const selected = status.data?.architectures.find((a) => a.key === architecture);
  const noneAvailable = status.data && !status.data.architectures.some((a) => a.available);

  const sessionList = (
    <div className="flex h-full flex-col">
      <div className="p-3">
        <Button variant="secondary" className="w-full justify-start" onClick={() => { newChat(); setShowList(false); }}>
          <MessageSquarePlus className="h-4 w-4" />New conversation
        </Button>
      </div>
      <p className="px-4 pb-1.5 text-[11px] font-medium uppercase tracking-[0.08em] text-muted">Recent</p>
      <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-3">
        {sessions.data?.length === 0 && <p className="px-2 py-3 text-[13px] text-muted">No conversations yet.</p>}
        {sessions.data?.map((s) => (
          <Link key={s.id} to={`${base}/chat/${s.id}`} onClick={() => setShowList(false)}
            className={cn("block rounded-control px-2.5 py-2 transition-colors", s.id === sessionId ? "bg-accent/10" : "hover:bg-elevated/50")}>
            <p className={cn("truncate text-[13.5px]", s.id === sessionId ? "font-medium text-accent" : "text-fg")}>{s.title}</p>
            <p className="mt-0.5 text-[11.5px] text-muted">{ARCH_LABELS[s.architecture]} - {formatDate(s.updated_at)}</p>
          </Link>
        ))}
      </div>
    </div>
  );

  return (
    <div className="flex h-full min-h-0">
      <aside className="hidden w-64 shrink-0 border-r border-border/60 bg-surface/30 xl:block">{sessionList}</aside>
      {showList && (
        <div className="fixed inset-0 z-40 xl:hidden">
          <div className="absolute inset-0 bg-black/60" onClick={() => setShowList(false)} aria-hidden />
          <aside className="absolute inset-y-0 left-0 w-72 max-w-[85vw] border-r border-border bg-surface animate-fade-in">{sessionList}</aside>
        </div>
      )}

      <section className="flex min-w-0 flex-1 flex-col">
        <div className="border-b border-border/60 px-3 py-3 sm:px-6">
          <div className="mx-auto flex w-full max-w-[860px] items-start gap-2">
            <Button variant="ghost" size="icon" className="mt-0.5 shrink-0 xl:hidden" onClick={() => setShowList(true)} aria-label="Show conversations">
              <PanelLeft className="h-[18px] w-[18px]" />
            </Button>
            <div className="min-w-0 flex-1">
              {status.isLoading ? <Spinner className="py-3" label="Checking models" /> : status.isError ? (
                <Alert tone="danger">{errorMessage(status.error, "Could not load the model status.")}</Alert>
              ) : (
                <ArchitectureCards compact architectures={status.data!.architectures} value={architecture ?? "rag"} disabled={busy}
                  onChange={(k) => { setArchitecture(k); try { localStorage.setItem(archKey(user?.id), k); } catch { /* storage unavailable */ } }} />
              )}
            </div>
          </div>
        </div>

        <div ref={scroller} className="min-h-0 flex-1 overflow-y-auto px-3 sm:px-6">
          <div className="mx-auto w-full max-w-[860px] py-6">
            {loadError && <Alert tone="danger">{loadError}</Alert>}
            {noneAvailable && (
              <Alert tone="warn" title="No architecture is available right now">
                {status.data!.ollama.reachable ? "The model or the dataset is not ready. An administrator can check the Models page." : "The Ollama service is not reachable from the server."}
              </Alert>
            )}
            {messages.length === 0 && !loadError ? (
              <div className="flex flex-col items-center px-2 pt-[8vh] text-center">
                <h1 className="text-2xl font-bold tracking-tight sm:text-[28px]">What would you like to know?</h1>
                <p className="mt-2.5 max-w-md text-sm leading-relaxed text-fg-2">
                  Ask about courses, prerequisites and what the catalog says.
                  {selected && <> Answers come from <span className="text-fg">{selected.label}</span>{selected.uses_retrieval && selected.dataset_version_number ? `, using dataset version ${selected.dataset_version_number}` : selected.key === "prompt_only" ? ", which has no access to the catalog" : ""}.</>}
                </p>
                <div className="mt-7 grid w-full max-w-xl gap-2 sm:grid-cols-2">
                  {suggestions.map((s) => (
                    <button key={s} type="button" disabled={busy || !architecture} onClick={() => submit(s)}
                      className="rounded-card border border-border/70 bg-card/50 px-4 py-3 text-left text-[13.5px] text-fg-2 transition-colors hover:border-accent/50 hover:text-fg disabled:opacity-50">
                      {s}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              <div className="space-y-7">
                {messages.map((m) => <ChatMessageView key={m.id} message={m} prerequisitePath={`${base}/prerequisites`} />)}
              </div>
            )}
          </div>
        </div>

        <div className="px-3 pb-4 pt-2 sm:px-6">
          <form onSubmit={onSubmit} className="mx-auto w-full max-w-[860px]">
            <div className="flex items-end gap-2 rounded-panel border border-border bg-surface p-2 shadow-raised transition-colors focus-within:border-accent/60">
              <label htmlFor="chat-input" className="sr-only">Your question</label>
              <textarea id="chat-input" ref={inputRef} value={draft} onChange={(e) => setDraft(e.target.value)} onKeyDown={onKeyDown} rows={1}
                placeholder={architecture ? "Ask about a course, its prerequisites or what it covers" : "No architecture available"} disabled={!architecture}
                maxLength={2000} className="max-h-40 min-h-[40px] flex-1 resize-none bg-transparent px-3 py-2 text-[15px] leading-relaxed text-fg placeholder:text-muted focus:outline-none"
                style={{ fieldSizing: "content" } as React.CSSProperties} />
              {busy ? (
                <Button type="button" variant="secondary" size="icon" onClick={stop} aria-label="Stop generating" title="Stop"><Square className="h-4 w-4" /></Button>
              ) : (
                <Button type="submit" size="icon" disabled={!draft.trim() || !architecture} aria-label="Send question"><ArrowUp className="h-[18px] w-[18px]" /></Button>
              )}
            </div>
            <p className="mt-2 text-center text-[11.5px] text-muted">
              Answers can be wrong. Check important decisions with your academic advisor.
            </p>
          </form>
        </div>
      </section>
    </div>
  );
}
