/** Extract the LAST complete JSON object from model output (fences, prose and multiple objects tolerated). */

export class JsonObjectError extends Error {}

function completeObject(text: string, start: number): { value: unknown; end: number } | null {
  let depth = 0;
  let inString = false;
  let escaped = false;
  for (let index = start; index < text.length; index += 1) {
    const char = text[index];
    if (inString) {
      if (escaped) {
        escaped = false;
      } else if (char === "\\") {
        escaped = true;
      } else if (char === '"') {
        inString = false;
      }
      continue;
    }
    if (char === '"') {
      inString = true;
      continue;
    }
    if (char === "{") {
      depth += 1;
    } else if (char === "}") {
      depth -= 1;
      if (depth === 0) {
        const body = text.slice(start, index + 1);
        try {
          return { value: JSON.parse(body) as unknown, end: index + 1 };
        } catch {
          return null;
        }
      }
    }
  }
  return null;
}

export function jsonObject(text: string): Record<string, unknown> {
  const stripped = text.trim();
  let found: Record<string, unknown> | null = null;
  let index = 0;
  while (index < stripped.length) {
    if (stripped[index] !== "{") {
      index += 1;
      continue;
    }
    const parsed = completeObject(stripped, index);
    if (parsed && parsed.value !== null && typeof parsed.value === "object" && !Array.isArray(parsed.value)) {
      found = parsed.value as Record<string, unknown>;
      index = parsed.end;
      continue;
    }
    index += 1;
  }
  if (found === null) {
    throw new JsonObjectError(`no JSON object in model output: ${text.slice(0, 200)}`);
  }
  return found;
}
