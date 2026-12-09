import { useCallback, useRef, useState } from "react";
import { streamChat, type StreamEvent } from "@/services/chatStream";
import type { ArchitectureKey, ChatMessage } from "@/types";

interface Options {
  onSession?: (sessionId: number) => void;
  onFinished?: () => void;
}

/** Holds the visible conversation and applies streaming events to the answer being generated. */
export function useChatStream({ onSession, onFinished }: Options = {}) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [busy, setBusy] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const counter = useRef(0);

  const patchLast = useCallback((patch: (m: ChatMessage) => ChatMessage) => {
    setMessages((prev) => {
      if (!prev.length) return prev;
      const next = prev.slice();
      next[next.length - 1] = patch(next[next.length - 1]);
      return next;
    });
  }, []);

  const send = useCallback(
    async (question: string, architecture: ArchitectureKey, sessionId: number | null) => {
      if (busy) return;
      const usesRetrieval = architecture === "rag" || architecture === "hybrid";
      const base = `local-${Date.now()}-${counter.current++}`;
      setMessages((prev) => [
        ...prev,
        { id: `${base}-u`, role: "user", content: question },
        { id: `${base}-a`, role: "assistant", content: "", architecture, streaming: true, phase: usesRetrieval ? "retrieving" : "thinking" },
      ]);
      setBusy(true);
      const controller = new AbortController();
      abortRef.current = controller;
      let finished = false;

      const handle = (event: StreamEvent) => {
        switch (event.type) {
          case "session":
            onSession?.(event.session_id);
            break;
          case "queued":
            patchLast((m) => ({ ...m, phase: "queued" }));
            break;
          case "meta":
            patchLast((m) => ({ ...m, model_name: event.model, sources: event.sources, phase: "thinking" }));
            break;
          case "thinking":
            patchLast((m) => ({ ...m, phase: "thinking" }));
            break;
          case "token":
            patchLast((m) => ({ ...m, content: m.content + event.text, phase: "answering" }));
            break;
          case "done":
            finished = true;
            patchLast((m) => ({
              ...m, content: event.answer, streaming: false, model_name: event.model, sources: event.sources, timings: event.timings,
              validation: { ...event.validation, warnings: event.warnings ?? [] },
            }));
            break;
          case "error":
            finished = true;
            // Text streamed before the failure is discarded: a partial answer must not look like a real one.
            patchLast((m) => ({ ...m, content: "", streaming: false, error: event.message, timings: event.timings ?? null,
              model_name: event.model ?? m.model_name }));
            break;
        }
      };

      try {
        await streamChat({ question, architecture, session_id: sessionId }, handle, controller.signal);
        if (!finished) patchLast((m) => ({ ...m, content: "", streaming: false, error: "The connection closed before the answer finished." }));
      } catch (e) {
        const aborted = (e as Error)?.name === "AbortError";
        patchLast((m) => ({ ...m, content: "", streaming: false,
          error: aborted ? "Stopped before the answer finished." : "Cannot reach the server. Check that the backend is running." }));
      } finally {
        setBusy(false);
        abortRef.current = null;
        onFinished?.();
      }
    },
    [busy, onSession, onFinished, patchLast],
  );

  const stop = useCallback(() => abortRef.current?.abort(), []);
  return { messages, setMessages, busy, send, stop };
}
