import { createNdjsonParser, type StreamEvent } from "@/services/chatStream";
import { parseDomains } from "@/lib/password";

describe("streaming NDJSON parser", () => {
  it("reassembles events split across chunks", () => {
    const events: StreamEvent[] = [];
    const p = createNdjsonParser((e) => events.push(e));
    p.push('{"type":"session","session_id":4}\n{"type":"tok');
    p.push('en","text":"Hel"}\n{"type":"token","text":"lo"}');
    p.flush();
    expect(events.map((e) => e.type)).toEqual(["session", "token", "token"]);
    expect(events.filter((e) => e.type === "token").map((e) => (e as { text: string }).text).join("")).toBe("Hello");
  });

  it("turns a malformed line into an error event instead of crashing", () => {
    const events: StreamEvent[] = [];
    const p = createNdjsonParser((e) => events.push(e));
    p.push("not json\n");
    expect(events[0]).toEqual({ type: "error", message: "Received a malformed response from the server." });
  });
});

describe("email domain parsing", () => {
  it("normalises and de-duplicates", () => {
    expect(parseDomains(" @College.edu, college.edu;students.college.edu ")).toEqual(["college.edu", "students.college.edu"]);
  });
});
