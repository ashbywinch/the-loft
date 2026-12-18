/** One page's pixel dimensions. */

import { finiteNumber } from "./numeric";

export class PageSize {
  readonly width: number;
  readonly height: number;

  constructor(width: number, height: number) {
    if (!Number.isFinite(width) || !Number.isFinite(height) || width <= 0 || height <= 0) {
      throw new Error(`a page has a positive finite size, got ${width}x${height}`);
    }
    this.width = width;
    this.height = height;
  }

  static fromDict(raw: unknown): PageSize {
    if (raw === null || typeof raw !== "object" || Array.isArray(raw)) {
      throw new Error("no page size — expected an object");
    }
    const value = raw as Record<string, unknown>;
    return new PageSize(finiteNumber(value.width, "width"), finiteNumber(value.height, "height"));
  }

  toDict(): { width: number; height: number } {
    return { width: this.width, height: this.height };
  }
}
