import { describe, expect, it } from "vitest";

import { SseParser, type SseMessage } from "./sse";

function parse(chunks: string[], initialId: string | null = null) {
  const messages: SseMessage[] = [];
  const retries: number[] = [];
  const comments: string[] = [];
  const parser = new SseParser(
    { onMessage: (message) => messages.push(message), onRetry: (ms) => retries.push(ms), onComment: (text) => comments.push(text) },
    initialId,
  );
  for (const chunk of chunks) parser.feed(chunk);
  return { messages, retries, comments, parser };
}

describe("SseParser", () => {
  it("parses id, event and data fields", () => {
    const { messages } = parse(['id: 42\nevent: evidence.added\ndata: {"seq":42}\n\n']);
    expect(messages).toEqual([{ id: "42", event: "evidence.added", data: '{"seq":42}', lastEventId: "42" }]);
  });

  it("joins multi-line data and defaults the event name to message", () => {
    const { messages } = parse(["data: line one\ndata: line two\n\n"]);
    expect(messages[0]).toMatchObject({ event: "message", data: "line one\nline two", id: null });
  });

  it("handles frames split across chunks, including a CRLF split between chunks", () => {
    const { messages } = parse(["id: 1\r", "\nevent: plan.cre", "ated\r\ndata: {}\r", "\n\r\n"]);
    expect(messages).toHaveLength(1);
    expect(messages[0]).toMatchObject({ id: "1", event: "plan.created", data: "{}" });
  });

  it("accepts CR-only line endings and strips a leading BOM", () => {
    const { messages } = parse(["﻿id: 3\revent: x\rdata: y\r\r"]);
    expect(messages[0]).toMatchObject({ id: "3", event: "x", data: "y" });
  });

  it("ignores comment lines (heartbeats) and frames without data", () => {
    const { messages, comments } = parse([": heartbeat\n\n", "event: noop\n\n", "data: real\n\n"]);
    expect(comments).toEqual(["heartbeat"]);
    expect(messages.map((message) => message.data)).toEqual(["real"]);
  });

  it("keeps the last event id across frames without an id (heartbeats never advance it)", () => {
    const { messages, parser } = parse(["id: 7\ndata: a\n\n", "event: heartbeat\ndata: {}\n\n"]);
    expect(messages[1]).toMatchObject({ event: "heartbeat", id: null, lastEventId: "7" });
    expect(parser.lastEventId).toBe("7");
  });

  it("reports numeric retry hints only", () => {
    const { retries } = parse(["retry: 3000\n", "retry: soon\n\n"]);
    expect(retries).toEqual([3000]);
  });

  it("ignores ids containing NULL and discards an unterminated trailing frame on end()", () => {
    const { messages, parser } = parse(["id: bad\u0000id\ndata: a\n\n", "data: partial"], "5");
    expect(messages[0]?.lastEventId).toBe("5");
    parser.end();
    expect(messages).toHaveLength(1);
  });
});
