/** A rectangle in page pixels — the geometry every box shares. */

import { finiteNumber } from "./numeric";
import { Point, pointSegmentDistance } from "./point";

const FIELDS = ["x0", "y0", "x1", "y1"] as const;

export class Rectangle {
  readonly x0: number;
  readonly y0: number;
  readonly x1: number;
  readonly y1: number;

  constructor(x0: number, y0: number, x1: number, y1: number) {
    this.x0 = x0;
    this.y0 = y0;
    this.x1 = x1;
    this.y1 = y1;
  }

  get width(): number {
    return this.x1 - this.x0;
  }

  get height(): number {
    return this.y1 - this.y0;
  }

  get cx(): number {
    return (this.x0 + this.x1) / 2;
  }

  get cy(): number {
    return (this.y0 + this.y1) / 2;
  }

  static fromDict(raw: unknown): Rectangle {
    if (raw === null || typeof raw !== "object" || Array.isArray(raw)) {
      throw new Error("a box record is not an object");
    }
    const value = raw as Record<string, unknown>;
    const missing = FIELDS.filter((key) => !(key in value));
    if (missing.length) {
      throw new Error(`a box record is missing [${missing.sort().join(", ")}]`);
    }
    const extra = Object.keys(value).filter((key) => !(FIELDS as readonly string[]).includes(key));
    if (extra.length) {
      throw new Error(`a box record carries fields that are not a box's: [${extra.sort().join(", ")}]`);
    }
    return new Rectangle(
      finiteNumber(value.x0, "x0"),
      finiteNumber(value.y0, "y0"),
      finiteNumber(value.x1, "x1"),
      finiteNumber(value.y1, "y1"),
    );
  }

  toDict(): { x0: number; y0: number; x1: number; y1: number } {
    return { x0: this.x0, y0: this.y0, x1: this.x1, y1: this.y1 };
  }

  overlaps(other: Rectangle): boolean {
    return this.x0 < other.x1 && other.x0 < this.x1 && this.y0 < other.y1 && other.y0 < this.y1;
  }

  joinBand(other: Rectangle): Rectangle {
    const width = other.x0 - this.x1;
    if (width <= 0) {
      const y = Math.min(this.y1, other.y1);
      return new Rectangle(this.x1, y, this.x1, y);
    }
    let top = Math.max(this.y0, other.y0);
    let bottom = Math.min(this.y1, other.y1);
    if (bottom <= top) {
      const centre = (this.y1 + other.y0) / 2;
      top = centre;
      bottom = centre;
    }
    const height = Math.min(this.height, other.height);
    const mid = (top + bottom) / 2;
    return new Rectangle(this.x1, mid - height / 2, other.x0, mid + height / 2);
  }

  distanceToSegment(a: Point, b: Point): number {
    if (this.crossesSegment(a, b)) {
      return 0;
    }
    const corners: Array<[number, number]> = [
      [this.x0, this.y0],
      [this.x1, this.y0],
      [this.x0, this.y1],
      [this.x1, this.y1],
    ];
    return Math.min(
      this.distanceToPoint(a.x, a.y),
      this.distanceToPoint(b.x, b.y),
      ...corners.map(([x, y]) => pointSegmentDistance(x, y, a, b)),
    );
  }

  crossesSegment(a: Point, b: Point): boolean {
    let t0 = 0;
    let t1 = 1;
    const dx = b.x - a.x;
    const dy = b.y - a.y;
    const edges: Array<[number, number]> = [
      [-dx, a.x - this.x0],
      [dx, this.x1 - a.x],
      [-dy, a.y - this.y0],
      [dy, this.y1 - a.y],
    ];
    for (const [p, q] of edges) {
      if (p === 0) {
        if (q < 0) return false;
        continue;
      }
      const r = q / p;
      if (p < 0) {
        if (r > t1) return false;
        t0 = Math.max(t0, r);
      } else {
        if (r < t0) return false;
        t1 = Math.min(t1, r);
      }
    }
    return true;
  }

  distanceToPoint(x: number, y: number): number {
    return Math.hypot(Math.max(this.x0 - x, 0, x - this.x1), Math.max(this.y0 - y, 0, y - this.y1));
  }
}
