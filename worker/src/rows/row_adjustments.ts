/** The reviewer's drawn row lines: normalized polylines. */

import { isWirePoint } from "./point";

export type RowLine = Array<[number, number]>;
export type RowLines = RowLine[];

export class RowAdjustments {
  readonly lines: RowLines;

  constructor(lines: RowLines = []) {
    this.lines = lines;
  }

  static fromDict(raw: unknown): RowAdjustments {
    if (raw === null || typeof raw !== "object" || Array.isArray(raw)) {
      throw new Error("not a RowAdjustments (no top-level 'lines' list)");
    }
    const lines = (raw as Record<string, unknown>).lines;
    if (!Array.isArray(lines)) {
      throw new Error("not a RowAdjustments (no top-level 'lines' list)");
    }
    lines.forEach((line, index) => {
      if (!Array.isArray(line) || !line.every(isWirePoint)) {
        throw new Error(`lines[${index}] — expected a polyline of [x, y] pairs`);
      }
    });
    return new RowAdjustments(lines as RowLines);
  }

  toDict(): { lines: Array<Array<[number, number]>> } {
    return { lines: this.lines.map((line) => line.map(([x, y]) => [x, y] as [number, number])) };
  }
}
