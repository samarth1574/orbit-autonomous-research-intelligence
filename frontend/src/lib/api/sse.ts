/**
 * Incremental Server-Sent Events parser following the WHATWG "event stream
 * interpretation" rules: LF, CR and CRLF line endings (also split across
 * chunks), a leading BOM, comment lines (`:` heartbeats), multi-line `data`,
 * `id` (ignored when it contains NULL) and `retry` (digits only).
 */

export interface SseMessage {
  /** `event:` field, or `"message"` when absent. */
  event: string;
  /** `data:` lines joined with `\n`. */
  data: string;
  /** The `id:` value carried by this frame, or null when the frame had none. */
  id: string | null;
  /** The parser's last-event-ID buffer after this frame (what a reconnect should resume from). */
  lastEventId: string | null;
}

export interface SseParserHandlers {
  onMessage: (message: SseMessage) => void;
  onRetry?: (milliseconds: number) => void;
  onComment?: (text: string) => void;
}

export class SseParser {
  private readonly handlers: SseParserHandlers;
  private buffer = "";
  private dataLines: string[] = [];
  private eventType = "";
  private frameId: string | null = null;
  private lastEventIdBuffer: string | null;
  private pendingCarriageReturn = false;
  private started = false;

  constructor(handlers: SseParserHandlers, initialLastEventId: string | null = null) {
    this.handlers = handlers;
    this.lastEventIdBuffer = initialLastEventId;
  }

  get lastEventId(): string | null {
    return this.lastEventIdBuffer;
  }

  feed(chunk: string): void {
    let text = chunk;
    if (!text) return;
    if (!this.started) {
      this.started = true;
      if (text.startsWith("﻿")) text = text.slice(1);
    }
    if (this.pendingCarriageReturn) {
      this.pendingCarriageReturn = false;
      // The previous chunk ended with CR; a leading LF completes that CRLF.
      if (text.startsWith("\n")) text = text.slice(1);
    }
    this.buffer += text;

    let lineStart = 0;
    let index = 0;
    while (index < this.buffer.length) {
      const char = this.buffer[index];
      if (char === "\n" || char === "\r") {
        const line = this.buffer.slice(lineStart, index);
        if (char === "\r") {
          if (index + 1 < this.buffer.length) {
            if (this.buffer[index + 1] === "\n") index += 1;
          } else {
            this.pendingCarriageReturn = true;
          }
        }
        lineStart = index + 1;
        this.processLine(line);
      }
      index += 1;
    }
    this.buffer = this.buffer.slice(lineStart);
  }

  /** End of stream: an incomplete trailing frame is discarded, as the spec requires. */
  end(): void {
    this.buffer = "";
    this.dataLines = [];
    this.eventType = "";
    this.frameId = null;
    this.pendingCarriageReturn = false;
  }

  private processLine(line: string): void {
    if (line === "") {
      this.dispatch();
      return;
    }
    if (line.startsWith(":")) {
      this.handlers.onComment?.(line.slice(1).trimStart());
      return;
    }
    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);

    switch (field) {
      case "event":
        this.eventType = value;
        break;
      case "data":
        this.dataLines.push(value);
        break;
      case "id":
        if (!value.includes("\0")) {
          this.lastEventIdBuffer = value === "" ? null : value;
          this.frameId = value === "" ? null : value;
        }
        break;
      case "retry":
        if (/^\d+$/.test(value)) this.handlers.onRetry?.(Number(value));
        break;
      default:
        // Unknown fields are ignored.
        break;
    }
  }

  private dispatch(): void {
    if (this.dataLines.length === 0) {
      this.eventType = "";
      this.frameId = null;
      return;
    }
    const message: SseMessage = {
      event: this.eventType || "message",
      data: this.dataLines.join("\n"),
      id: this.frameId,
      lastEventId: this.lastEventIdBuffer,
    };
    this.dataLines = [];
    this.eventType = "";
    this.frameId = null;
    this.handlers.onMessage(message);
  }
}
