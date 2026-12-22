import type { TurnEvent } from "./types";

const eventNames = new Set([
  "turn_started",
  "tool_started",
  "tool_finished",
  "message_delta",
  "recommendations",
  "cart_updated",
  "preview_ready",
  "approval_required",
  "order_updated",
  "turn_error",
  "turn_finished",
]);

export async function readEvents(
  response: Response,
  last: number,
  onEvent: (id: number, event: TurnEvent) => void,
) {
  if (!response.body || !response.headers.get("content-type")?.startsWith("text/event-stream")) {
    throw new Error("Missing event stream");
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let incoming = "";
  try {
    for (;;) {
      const { value, done } = await reader.read();
      incoming += decoder.decode(value, { stream: !done });
      if (incoming.length > 1024 * 1024) throw new Error("Invalid event size");
      const frames = incoming.split(/\r?\n\r?\n/);
      incoming = frames.pop() ?? "";
      for (const frame of frames) {
        let id = 0;
        let name = "";
        const lines = [];
        for (const line of frame.split(/\r?\n/)) {
          if (line.startsWith("id:")) id = Number(line.slice(3).trim());
          else if (line.startsWith("event:")) name = line.slice(6).trim();
          else if (line.startsWith("data:")) lines.push(line.slice(5).replace(/^ /, ""));
        }
        if (!lines.length || id <= last) continue;
        if (id !== last + 1) throw new Error("Incomplete event stream");
        const event: unknown = JSON.parse(lines.join("\n"));
        if (!event || typeof event !== "object" || !("type" in event) || event.type !== name) {
          throw new Error("Invalid event frame");
        }
        last = id;
        if (eventNames.has(name)) onEvent(id, event as TurnEvent);
      }
      if (done) break;
    }
  } finally {
    await reader.cancel().catch(() => undefined);
    reader.releaseLock();
  }
}
