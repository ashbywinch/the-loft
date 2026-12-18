/** One word on the page: its rectangle and its measurements. */

import { finiteNumber, optionalFiniteNumber } from "./numeric";
import { Rectangle } from "./rectangle";

export interface WordMeasurements {
  baseline?: number | null;
  waistline?: number | null;
  fontSize?: number;
  line?: number | null;
}

export class Word {
  static readonly RULE_ASPECT = 8.0;

  readonly rect: Rectangle;
  readonly baseline: number | null;
  readonly waistline: number | null;
  line: number | null;
  private readonly measuredFontSize: number;

  constructor(x0: number, y0: number, x1: number, y1: number, measurements: WordMeasurements = {}) {
    this.rect = new Rectangle(x0, y0, x1, y1);
    this.baseline = measurements.baseline ?? null;
    this.waistline = measurements.waistline ?? null;
    this.line = measurements.line ?? null;
    this.measuredFontSize = measurements.fontSize ?? 0;
  }

  get x0(): number {
    return this.rect.x0;
  }
  get y0(): number {
    return this.rect.y0;
  }
  get x1(): number {
    return this.rect.x1;
  }
  get y1(): number {
    return this.rect.y1;
  }
  get width(): number {
    return this.rect.width;
  }
  get height(): number {
    return this.rect.height;
  }
  get cx(): number {
    return this.rect.cx;
  }
  get cy(): number {
    return this.rect.cy;
  }

  get fontSize(): number {
    if (this.baseline !== null && this.waistline !== null) {
      return this.baseline - this.waistline;
    }
    return this.measuredFontSize;
  }

  isRule(): boolean {
    return this.width >= Word.RULE_ASPECT * this.height;
  }

  isLetter(): boolean {
    return this.width < 0.75 * this.height;
  }

  static fromDict(raw: unknown, requireMeasures = false): Word {
    if (raw === null || typeof raw !== "object" || Array.isArray(raw)) {
      throw new Error("a word record is not an object");
    }
    const value = raw as Record<string, unknown>;
    if (requireMeasures) {
      const fields = ["line", "baseline", "waistline"];
      const missing = fields.filter((key) => !(key in value));
      if (missing.length) {
        throw new Error(`word record missing [${missing.sort().join(", ")}] — not a raw word record`);
      }
    }
    const line = optionalFiniteNumber(value.line, "line");
    if (line !== null && !Number.isInteger(line)) {
      throw new Error(`line must be an integer: ${String(value.line)}`);
    }
    const fontSize = value.font_size;
    return new Word(
      finiteNumber(value.x0, "x0"),
      finiteNumber(value.y0, "y0"),
      finiteNumber(value.x1, "x1"),
      finiteNumber(value.y1, "y1"),
      {
        baseline: optionalFiniteNumber(value.baseline, "baseline"),
        waistline: optionalFiniteNumber(value.waistline, "waistline"),
        line,
        fontSize: fontSize === undefined || fontSize === null ? 0 : finiteNumber(fontSize, "font_size"),
      },
    );
  }

  toDict(): Record<string, unknown> {
    const out: Record<string, unknown> = this.rect.toDict();
    if (this.line !== null) out.line = this.line;
    if (this.baseline !== null) out.baseline = this.baseline;
    if (this.waistline !== null) out.waistline = this.waistline;
    return out;
  }
}
