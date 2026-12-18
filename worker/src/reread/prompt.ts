/** The remote re-read prompt: verbatim row transcription on the view image. */

import { PageSize, Row } from "../rows";
import raw from "./reread_prompt.json";

export class RereadPromptError extends Error {}

function promptField(rawValue: unknown, key: string): string {
  if (rawValue === null || typeof rawValue !== "object" || Array.isArray(rawValue)) {
    throw new RereadPromptError("reread_prompt.json must hold a JSON object");
  }
  const value = (rawValue as Record<string, unknown>)[key];
  if (typeof value !== "string" || !value.trim()) {
    throw new RereadPromptError(`reread_prompt.json is missing the prompt field '${key}'`);
  }
  return value;
}

export class RereadPrompt {
  static readonly SYSTEM = promptField(raw, "system");
  static readonly HEADER = promptField(raw, "header");
  static readonly FORMAT = promptField(raw, "format");

  static user(rows: readonly Row[], pageSize: PageSize): string {
    const bands = rows.map((row) => {
      const band = row.band;
      const coords = [band.x0, band.y0, band.x1, band.y1].map((value, index) =>
        Math.round((value / (index % 2 === 0 ? pageSize.width : pageSize.height)) * 1000),
      );
      return `row ${row.number}: band [${coords.join(", ")}]`;
    });
    return [RereadPrompt.HEADER, ...bands, RereadPrompt.FORMAT].join("\n");
  }

  static load(rawValue: unknown): { system: string; header: string; format: string } {
    return {
      system: promptField(rawValue, "system"),
      header: promptField(rawValue, "header"),
      format: promptField(rawValue, "format"),
    };
  }
}
