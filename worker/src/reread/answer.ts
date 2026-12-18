/** Parsing the VLM's per-row transcription answer. */

import { jsonObject } from "../json_object";

export class RereadAnswerError extends Error {}

function isJsonObject(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

export function parseRereadAnswer(raw: string, rowCount: number): Record<string, string> {
  let parsed: Record<string, unknown>;
  try {
    parsed = jsonObject(raw);
  } catch (error) {
    throw new RereadAnswerError(
      `the re-read answer is not JSON: ${error instanceof Error ? error.message : String(error)}`,
    );
  }
  const entries = parsed.rows;
  if (!Array.isArray(entries)) {
    throw new RereadAnswerError("the re-read answer has no rows list");
  }
  const texts = new Map<number, string>();
  for (const entry of entries) {
    if (!isJsonObject(entry)) {
      throw new RereadAnswerError(`a re-read row entry is not an object: ${JSON.stringify(entry)}`);
    }
    const row = entry.row;
    if (typeof row !== "number" || !Number.isInteger(row) || row < 1 || row > rowCount) {
      throw new RereadAnswerError(`a re-read row entry names row ${String(row)} outside 1..${rowCount}`);
    }
    if (texts.has(row)) {
      throw new RereadAnswerError(`the re-read answer names row ${row} twice`);
    }
    const text = entry.text;
    if (typeof text !== "string") {
      throw new RereadAnswerError(`row ${row} has no text string: ${JSON.stringify(entry)}`);
    }
    texts.set(row, text.trim());
  }
  const missing: number[] = [];
  for (let row = 1; row <= rowCount; row += 1) {
    if (!texts.has(row)) {
      missing.push(row);
    }
  }
  if (missing.length) {
    throw new RereadAnswerError(`the re-read answer omits rows ${missing.join(", ")}`);
  }
  const ordered: Record<string, string> = {};
  for (let row = 1; row <= rowCount; row += 1) {
    ordered[String(row)] = texts.get(row) ?? "";
  }
  return ordered;
}
