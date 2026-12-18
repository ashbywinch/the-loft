/** The Worker's JSON, problem+json and request-body boundary. */

export function jsonResponse(body: unknown, status = 200, headers?: Headers): Response {
  const merged = headers ?? new Headers();
  merged.set("Content-Type", "application/json; charset=utf-8");
  return new Response(JSON.stringify(body), { status, headers: merged });
}

export function escapeHtml(text: string): string {
  return text
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

export function problemResponse(status: number, title: string, detail: string, headers?: Headers): Response {
  const merged = headers ?? new Headers();
  merged.set("Content-Type", "application/problem+json; charset=utf-8");
  return new Response(JSON.stringify({ type: "about:blank", title, status, detail }), { status, headers: merged });
}

export type ParsedBody = { ok: true; value: Record<string, unknown> } | { ok: false; status: number; detail: string };

export function decodeSegment(encoded: string): string | null {
  try {
    const value = decodeURIComponent(encoded);
    return value && !value.includes("\0") ? value : null;
  } catch {
    return null;
  }
}

export function parseIfMatch(header: string | null): number | null {
  if (!header) {
    return null;
  }
  const trimmed = header.trim();
  const withoutWeak = trimmed.startsWith("W/") ? trimmed.slice(2) : trimmed;
  const quoted = /^"(\d+)"$/.exec(withoutWeak);
  if (quoted) {
    return Number(quoted[1]);
  }
  return /^\d+$/.test(withoutWeak) ? Number(withoutWeak) : null;
}

export async function parseJsonBody(request: Request, maxBytes = 64 * 1024): Promise<ParsedBody> {
  const raw = await request.text();
  if (raw.length > maxBytes) {
    return { ok: false, status: 413, detail: "request body too large" };
  }
  let value: unknown;
  try {
    value = JSON.parse(raw);
  } catch {
    return { ok: false, status: 400, detail: "request body must be valid JSON" };
  }
  if (value === null || typeof value !== "object" || Array.isArray(value)) {
    return { ok: false, status: 400, detail: "request body must be a JSON object" };
  }
  return { ok: true, value: value as Record<string, unknown> };
}
