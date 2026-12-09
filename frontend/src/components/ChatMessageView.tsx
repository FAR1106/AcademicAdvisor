import { AlertTriangle } from "lucide-react";
import { Link } from "react-router-dom";
import { ARCH_LABELS } from "@/components/ArchitectureCards";
import { RichText } from "@/components/RichText";
import { cn, formatSeconds } from "@/lib/utils";
import type { ChatMessage } from "@/types";

const PHASE_TEXT = { queued: "Waiting for the advisor", retrieving: "Searching the catalog", thinking: "Preparing an answer", answering: "Answering" } as const;

/** One chat message. Shows the answer, the catalog records it used and how long it took; detailed timing and
 *  token statistics are kept for the Evaluation pages, not shown to students. */
export function ChatMessageView({ message, prerequisitePath }: { message: ChatMessage; prerequisitePath: string }) {
  if (message.role === "user") {
    return (
      <div className="flex justify-end animate-fade-in">
        <div className="max-w-[85%] whitespace-pre-wrap rounded-panel rounded-br-md border border-border/60 bg-elevated/55 px-4 py-2.5 text-[15px] leading-relaxed sm:max-w-[75%]">
          {message.content}
        </div>
      </div>
    );
  }
  const total = message.timings?.total_ms;
  const arch = message.architecture;
  return (
    <div className="animate-fade-in">
      <div className="mb-1.5 flex items-center gap-2 text-[12.5px]">
        <span className={cn("h-1.5 w-1.5 rounded-full", message.error ? "bg-danger" : "bg-accent")} aria-hidden />
        <span className="font-medium text-fg-2">Advisor</span>
        {arch && <span className="text-muted">{ARCH_LABELS[arch]}</span>}
      </div>

      {message.error ? (
        <div role="alert" className="rounded-card border border-danger/30 bg-danger/[0.08] px-4 py-3 text-[14.5px] leading-relaxed text-fg">
          <p className="font-medium text-danger">No answer was generated</p>
          <p className="mt-1 text-fg-2">{message.error}</p>
        </div>
      ) : (
        <div className="rounded-panel rounded-tl-md border border-border/50 bg-card/50 px-4 py-3">
          {message.content && <RichText text={message.content} />}
          {message.streaming && (
            <div className={cn("flex items-center gap-2 text-[13px] text-fg-2", message.content && "mt-2")} role="status" aria-live="polite">
              <span className="flex gap-1" aria-hidden>
                {[0, 1, 2].map((n) => <span key={n} className="h-1.5 w-1.5 rounded-full bg-accent animate-pulse-dot" style={{ animationDelay: `${n * 0.18}s` }} />)}
              </span>
              {PHASE_TEXT[message.phase ?? "thinking"]}
            </div>
          )}

          {message.validation?.warnings?.map((w) => (
            <p key={w} className="mt-2.5 flex items-start gap-2 text-[13px] leading-relaxed text-warn">
              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />{w}
            </p>
          ))}

          {!message.streaming && ((message.sources?.length ?? 0) > 0 || total != null) && (
            <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-2 border-t border-border/40 pt-2.5 text-[12px] text-muted">
              {message.sources && message.sources.length > 0 && (
                <span className="flex flex-wrap items-center gap-1.5">
                  <span>Sources</span>
                  {message.sources.map((s) => (
                    <Link key={`${s.course_code}-${s.match}`} to={`${prerequisitePath}/${encodeURIComponent(s.course_code)}`}
                      title={s.title ?? s.course_code}
                      className={cn("rounded-full border px-2 py-0.5 transition-colors hover:border-accent/60 hover:text-accent",
                        s.match === "exact" ? "border-accent/35 text-fg" : "border-border text-fg-2")}>
                      {s.course_code}
                    </Link>
                  ))}
                </span>
              )}
              {total != null && <span className="num ml-auto">Answered in {formatSeconds(total)}</span>}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
