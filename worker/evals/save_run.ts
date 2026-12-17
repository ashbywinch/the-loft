/** Keep one eval flow's run: its wire record and its whole conversation. */

import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const EVAL_RUN_DIR = process.env.EVAL_RUN_DIR || "eval-runs";

function slug(name: string): string {
  return name
    .toLowerCase()
    .split("")
    .map((char) => (/[a-z0-9]/.test(char) ? char : "-"))
    .join("")
    .replace(/^-+|-+$/g, "");
}

export function saveRun(
  name: string,
  payload: Record<string, unknown>,
  conversation: string,
  directory: string | null = null,
): void {
  const target = directory ?? EVAL_RUN_DIR;
  mkdirSync(target, { recursive: true });
  writeFileSync(join(target, `${slug(name)}.json`), JSON.stringify({ ...payload, conversation }, null, 1), "utf8");
}
