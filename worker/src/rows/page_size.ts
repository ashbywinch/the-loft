/** One page's pixel dimensions. */

export class PageSize {
  readonly width: number;
  readonly height: number;

  constructor(width: number, height: number) {
    if (width <= 0 || height <= 0) {
      throw new Error(`a page has a positive size, got ${width}x${height}`);
    }
    this.width = width;
    this.height = height;
  }

  static fromDict(raw: unknown): PageSize {
    if (raw === null || typeof raw !== "object" || Array.isArray(raw)) {
      throw new Error("no page size — expected an object");
    }
    const value = raw as Record<string, unknown>;
    return new PageSize(Number(value.width), Number(value.height));
  }

  toDict(): { width: number; height: number } {
    return { width: this.width, height: this.height };
  }
}
