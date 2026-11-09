/**
 * Minimal Server-Sent-Events stream reader, built on `fetch` + `ReadableStream`.
 *
 * Where this sits in the flow:
 *   nih.api.routers.rca (SSE responses) -> [this module] -> src/hooks/use-rca-stream.ts.
 *
 * Why not the browser's `EventSource`: it only supports GET requests, and
 * `POST /api/rca/stream` needs a JSON body -- this reads the same
 * `event: <name>\ndata: <json>\n\n` wire format directly off the response
 * stream instead.
 */

export interface SseMessage {
  event: string;
  data: string;
}

/** Split one already-decoded SSE block (no trailing blank line) into its event/data fields. */
function parseBlock(block: string): SseMessage {
  let event = "message";
  const dataLines: string[] = [];
  for (const line of block.split("\n")) {
    if (line.startsWith("event:")) {
      event = line.slice("event:".length).trim();
    } else if (line.startsWith("data:")) {
      dataLines.push(line.slice("data:".length).trim());
    }
  }
  return { event, data: dataLines.join("\n") };
}

/** Stream an SSE response as parsed `{event, data}` messages, in order. */
export async function* streamSse(
  input: RequestInfo | URL,
  init?: RequestInit,
): AsyncGenerator<SseMessage> {
  const response = await fetch(input, init);
  if (!response.ok || !response.body) {
    throw new Error(`SSE request failed: ${response.status}`);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    let separatorIndex = buffer.indexOf("\n\n");
    while (separatorIndex !== -1) {
      const block = buffer.slice(0, separatorIndex);
      buffer = buffer.slice(separatorIndex + 2);
      if (block.trim()) yield parseBlock(block);
      separatorIndex = buffer.indexOf("\n\n");
    }
  }
}
