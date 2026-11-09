/**
 * Typed client for the Network Intelligence Hub backend (nih.api).
 *
 * Where this sits in the flow:
 *   FastAPI (backend/src/nih/api/routers/*) -> [this module] -> src/hooks/*.
 *
 * What it does:
 *   One thin function per endpoint, all returning parsed JSON typed against
 *   src/lib/types.ts. `NEXT_PUBLIC_API_BASE_URL` points at the FastAPI dev
 *   server (defaults to http://localhost:8000, matching `just run-api`).
 */

import type {
  ClockResponse,
  HealthResponse,
  IncidentsResponse,
  OverviewResponse,
  PowerBIConfigResponse,
  RCACachedRunsResponse,
  RCASaveResponse,
  ToolResult,
} from "@/lib/types";

const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_BASE_URL?.replace(/\/$/, "") ?? "http://localhost:8000";

/** Raised when a backend call returns a non-2xx status. */
export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

/** Pull the real message out of a failed response's JSON `{"detail": "..."}` body. */
async function _errorDetail(response: Response, fallback: string): Promise<string> {
  try {
    const body: unknown = await response.json();
    if (body && typeof body === "object" && typeof (body as { detail?: unknown }).detail === "string") {
      return (body as { detail: string }).detail;
    }
  } catch {
    // Not JSON (or empty body) -- fall through to the generic message.
  }
  return fallback;
}

async function getJson<T>(path: string, params?: Record<string, string>): Promise<T> {
  const url = new URL(`${API_BASE_URL}${path}`);
  for (const [key, value] of Object.entries(params ?? {})) {
    url.searchParams.set(key, value);
  }
  const response = await fetch(url, { cache: "no-store" });
  if (!response.ok) {
    const detail = await _errorDetail(response, `GET ${path} failed: ${response.status}`);
    throw new ApiError(response.status, detail);
  }
  return response.json() as Promise<T>;
}

async function postJson<T>(path: string, body: unknown): Promise<T> {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!response.ok) {
    const detail = await _errorDetail(response, `POST ${path} failed: ${response.status}`);
    throw new ApiError(response.status, detail);
  }
  return response.json() as Promise<T>;
}

export function getClock(): Promise<ClockResponse> {
  return getJson<ClockResponse>("/api/clock");
}

export function getOverview(asOf: string): Promise<OverviewResponse> {
  return getJson<OverviewResponse>("/api/overview", { as_of: asOf });
}

export function getIncidents(asOf: string): Promise<IncidentsResponse> {
  return getJson<IncidentsResponse>("/api/incidents", { as_of: asOf });
}

export function getKbDocuments(asOf: string): Promise<ToolResult> {
  return getJson<ToolResult>("/api/kb/documents", { as_of: asOf });
}

export function getKbSearch(query: string, asOf: string): Promise<ToolResult> {
  return getJson<ToolResult>("/api/kb/search", { q: query, as_of: asOf });
}

export function getKbDocument(docId: string, asOf: string): Promise<ToolResult> {
  return getJson<ToolResult>(`/api/kb/document/${encodeURIComponent(docId)}`, { as_of: asOf });
}

export function getPowerBIConfig(): Promise<PowerBIConfigResponse> {
  return getJson<PowerBIConfigResponse>("/api/powerbi/config");
}

export function saveRcaRun(name: string): Promise<RCASaveResponse> {
  return postJson<RCASaveResponse>("/api/rca/save", { name });
}

export function getCachedRcaRuns(): Promise<RCACachedRunsResponse> {
  return getJson<RCACachedRunsResponse>("/api/rca/cached");
}

/** Service liveness + LLM reachability, for the topbar's "Offline" badge. Not under /api. */
export function getHealth(): Promise<HealthResponse> {
  return getJson<HealthResponse>("/health");
}

/** The base URL other modules (SSE) need directly rather than through `fetch` wrappers. */
export function apiBaseUrl(): string {
  return API_BASE_URL;
}
