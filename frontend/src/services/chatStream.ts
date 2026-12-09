import { refreshSession, tokenStore } from "@/services/api";
import type { ArchitectureKey, Source, Timings } from "@/types";

export type StreamEvent =
  | { type: "session"; session_id: number }
  | { type: "queued" }
  | { type: "meta"; architecture: ArchitectureKey; model: string | null; sources: Source[] }
  | { type: "thinking" }
  | { type: "token"; text: string }
  | {
      type: "done"; answer: string; architecture: ArchitectureKey; model: string | null; sources: Source[]; timings: Timings;
      warnings?: string[]; validation?: { ungrounded_codes?: string[]; not_in_catalog?: string[] };
    }
  | { type: "error"; message: string; architecture?: ArchitectureKey; model?: string | null; sources?: Source[]; timings?: Timings };

/** Parses newline-delimited JSON as it arrives, tolerating chunks that split a line. */
export function createNdjsonParser(onEvent: (event: StreamEvent) => void) {
  let buffer = "";
  return {
    push(chunk: string) {
      buffer += chunk;
      let newline = buffer.indexOf("\n");
      while (newline !== -1) {
        const line = buffer.slice(0, newline).trim();
        buffer = buffer.slice(newline + 1);
        if (line) {
          try {
            onEvent(JSON.parse(line) as StreamEvent);
          } catch {
            onEvent({ type: "error", message: "Received a malformed response from the server." });
          }
        }
        newline = buffer.indexOf("\n");
      }
    },
    flush() {
      const line = buffer.trim();
      buffer = "";
      if (line) {
        try {
          onEvent(JSON.parse(line) as StreamEvent);
        } catch {
          /* incomplete trailing line: ignore */
        }
      }
    },
  };
}

export async function streamChat(
  body: { question: string; architecture: ArchitectureKey; session_id: number | null },
  onEvent: (event: StreamEvent) => void,
  signal: AbortSignal,
): Promise<void> {
  const send = () => fetch("/api/chat/stream", {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${tokenStore.get() ?? ""}` },
    body: JSON.stringify(body),
    signal,
  });
  let response = await send();
  if (response.status === 401 && await refreshSession()) response = await send(); // access token expired: renew once
  if (!response.ok || !response.body) {
    let detail = `The server returned an error (${response.status}).`;
    try {
      const data = await response.json();
      if (typeof data?.detail === "string") detail = data.detail;
    } catch {
      /* keep the default message */
    }
    if (response.status === 401) detail = "Your session has expired. Please sign in again.";
    onEvent({ type: "error", message: detail });
    return;
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  const parser = createNdjsonParser(onEvent);
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    parser.push(decoder.decode(value, { stream: true }));
  }
  parser.flush();
}
