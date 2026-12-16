/** The document's own line that names the subject, ported from pipeline/identify/surfacing.py. */

import { fold } from "../review/fold";

const PAGE_MARKER = /^[\s\-–—=_*~[\](){}]*page\s*\d+(?:\s*(?:of|\/)\s*\d+)?[\s\-–—=_*~[\](){}]*$/i;
const INLINE_MARKER = /\s*[—–=~*]{1,}\s*page\s*\d+(?:\s*(?:of|\/)\s*\d+)?\s*[—–=~*]{1,}\s*/gi;
const NOT_A_NAME = new Set(["mr", "mrs", "miss", "ms", "dr", "sir", "lady", "lord", "jr", "sr", "ii", "iii", "iv"]);

function* documentLines(text: string): Generator<string> {
  for (const rawLine of text.replace(/\r\n/g, "\n").replace(/\r/g, "\n").split("\n")) {
    const line = rawLine.split(/\s+/).filter(Boolean).join(" ");
    if (!line || PAGE_MARKER.test(line)) {
      continue;
    }
    const cleaned = line.replace(INLINE_MARKER, " ").split(/\s+/).filter(Boolean).join(" ");
    if (cleaned) {
      yield cleaned;
    }
  }
}

function nameWords(name: string): string[] {
  const words = name
    .split(/\s+/)
    .filter((word) => word.replace(/\.+$/, "").length >= 2 && !NOT_A_NAME.has(word.toLowerCase()));
  if (words.length > 1) {
    return words;
  }
  return words.length && words[0] !== name ? words : [];
}

function candidateNames(names: readonly string[]): string[] {
  const out: string[] = [];
  const seen = new Set<string>();
  for (const name of names) {
    const stripped = name.split(/\s+/).filter(Boolean).join(" ");
    if (!stripped) continue;
    for (const candidate of [stripped, ...nameWords(stripped)]) {
      const key = candidate.toLowerCase();
      if (!seen.has(key)) {
        seen.add(key);
        out.push(candidate);
      }
    }
  }
  return out;
}

function escapeRegex(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function lineNames(line: string, name: string): boolean {
  const pattern = new RegExp(`(?<![\\p{L}\\p{N}_])${escapeRegex(fold(name))}(?![\\p{L}\\p{N}_])`, "u");
  return pattern.test(fold(line));
}

function lineNamesSubject(line: string, candidates: readonly string[]): boolean {
  return candidates.some((candidate) => lineNames(line, candidate));
}

export function surfacingQuote(text: string, names: readonly string[], hint = ""): string {
  const lines = [...documentLines(text)];
  const candidates = candidateNames(names);
  const normalizedHint = hint.split(/\s+/).filter(Boolean).join(" ");
  if (normalizedHint) {
    const foldedHint = fold(normalizedHint);
    for (const line of lines) {
      if (fold(line).includes(foldedHint) && lineNamesSubject(line, candidates)) {
        return line;
      }
    }
  }
  return lines.find((line) => lineNamesSubject(line, candidates)) ?? "";
}
