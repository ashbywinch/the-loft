/** The page's rows from the reviewer's drawn lines and the words' own lines. */

import { PageSize } from "./page_size";
import { Point, pointSegmentDistance } from "./point";
import { Rectangle } from "./rectangle";
import { Row, RowWire } from "./row";
import { RowAdjustments, RowLine } from "./row_adjustments";
import { Traces } from "./traces";
import { Word } from "./word";

function compareNumbers(left: number, right: number): number {
  return left < right ? -1 : left > right ? 1 : 0;
}

function comparePoints(left: Point, right: Point): number {
  return compareNumbers(left.x, right.x) || compareNumbers(left.y, right.y);
}

function pointMin(points: readonly Point[]): number {
  return Math.min(...points.map((point) => point.x));
}

function pointMax(points: readonly Point[]): number {
  return Math.max(...points.map((point) => point.x));
}

function pointYMin(points: readonly Point[]): number {
  return Math.min(...points.map((point) => point.y));
}

function pointYMax(points: readonly Point[]): number {
  return Math.max(...points.map((point) => point.y));
}

class Span {
  readonly points: readonly Point[];
  readonly slope: number;

  constructor(points: readonly Point[], slope: number) {
    this.points = points;
    this.slope = slope;
  }

  get xLo(): number {
    return pointMin(this.points);
  }
  get xHi(): number {
    return pointMax(this.points);
  }
  get yLo(): number {
    return pointYMin(this.points);
  }
  get yHi(): number {
    return pointYMax(this.points);
  }

  distanceTo(box: Rectangle): number {
    if (this.points.length < 2) {
      return box.distanceToPoint(this.points[0].x, this.points[0].y);
    }
    let best = Number.POSITIVE_INFINITY;
    for (let index = 0; index + 1 < this.points.length; index += 1) {
      best = Math.min(best, box.distanceToSegment(this.points[index], this.points[index + 1]));
    }
    return best;
  }

  distanceToPoint(x: number, y: number): number {
    if (this.points.length < 2) {
      return Math.hypot(x - this.points[0].x, y - this.points[0].y);
    }
    let best = Number.POSITIVE_INFINITY;
    for (let index = 0; index + 1 < this.points.length; index += 1) {
      best = Math.min(best, pointSegmentDistance(x, y, this.points[index], this.points[index + 1]));
    }
    return best;
  }
}

function lineSpans(adjustments: RowAdjustments, pageSize: PageSize): Span[] {
  const spans: Span[] = [];
  for (const line of adjustments.lines) {
    const points: Point[] = line.map(([x, y]) => ({ x: x * pageSize.width, y: y * pageSize.height }));
    if (!points.length) continue;
    const first = points[0];
    const last = points[points.length - 1];
    const [start, end] = comparePoints(first, last) <= 0 ? [first, last] : [last, first];
    spans.push(new Span(points, (Math.atan2(end.y - start.y, end.x - start.x) * 180) / Math.PI));
  }
  return spans;
}

class Claims {
  static readonly TOUCH_FRACTION = 0.38;
  static readonly SPACING_RATIO = 1.6;
  static readonly BUTT_GAP_MIN = 4.0;
  static readonly MAX_LINE_SLOPE_DEG = 6.0;

  readonly words: readonly Word[];
  readonly unit: number;
  readonly spacing: number;
  readonly touch: number;
  readonly spans: Span[];
  readonly pageSize: PageSize;
  readonly discounted = new Set<number>();
  private ownerOf: Array<number | null> | null = null;

  constructor(words: readonly Word[], adjustments: RowAdjustments, pageSize: PageSize) {
    this.words = words;
    this.unit = words.length ? this.writingHeight() : 0;
    this.spacing = Claims.SPACING_RATIO * this.unit;
    this.touch = Claims.TOUCH_FRACTION * this.unit;
    this.spans = lineSpans(adjustments, pageSize);
    this.pageSize = pageSize;
  }

  rows(): Row[] {
    const ownerOf = this.claimed();
    const groups = new Map<string, number[]>();
    ownerOf.forEach((owner, index) => {
      if (owner !== null) {
        const key = `drawn\u0000${owner}`;
        if (!groups.has(key)) groups.set(key, []);
        groups.get(key)!.push(index);
        return;
      }
      const ownLine = this.words[index].line;
      if (ownLine !== null && !this.discounted.has(index)) {
        const key = `draft\u0000${ownLine}`;
        if (!groups.has(key)) groups.set(key, []);
        groups.get(key)!.push(index);
      }
    });
    const keys = [...groups.keys()].sort((left, right) => {
      const leftMin = Math.min(...groups.get(left)!.map((index) => this.words[index].cy));
      const rightMin = Math.min(...groups.get(right)!.map((index) => this.words[index].cy));
      return compareNumbers(leftMin, rightMin);
    });
    const rows: Row[] = [];
    for (const key of keys) {
      const sortable = groups
        .get(key)!
        .map((index) => this.words[index])
        .sort((left, right) => compareNumbers(left.y0, right.y0) || compareNumbers(left.x0, right.x0));
      rows.push(
        new Row({
          id: `seg-${rows.length + 1}`,
          kind: "body",
          number: rows.length + 1,
          wordBoxes: sortable,
          band: new Rectangle(
            Math.min(...sortable.map((word) => word.x0)),
            Math.min(...sortable.map((word) => word.y0)),
            Math.max(...sortable.map((word) => word.x1)),
            Math.max(...sortable.map((word) => word.y1)),
          ),
        }),
      );
    }
    return rows;
  }

  private claimed(): Array<number | null> {
    if (this.ownerOf !== null) return this.ownerOf;
    const ownerOf: Array<number | null> = new Array(this.words.length).fill(null);
    const covered = this.spans.map((span) => this.covered(span));
    const under = this.spans.map((span) => this.under(span));
    const widths = this.lineWidths();
    const replacing = this.spans.map((span, index) => this.replaced(span, covered[index], under[index], widths));
    this.words.forEach((word, index) => {
      if (this.isRule(word)) return;
      let best: [number, number] | null = null;
      this.spans.forEach((span, spanIndex) => {
        const candidate =
          (word.line !== null && replacing[spanIndex].has(word.line)) ||
          (covered[spanIndex].has(index) && span.distanceToPoint(word.cx, word.cy) <= this.unit / 2);
        if (!candidate) return;
        const distance = span.distanceTo(word.rect);
        if (best === null || distance < best[0] || (distance === best[0] && spanIndex < best[1])) {
          best = [distance, spanIndex];
        }
      });
      if (best !== null) ownerOf[index] = best[1];
    });
    this.discountAnnotations(ownerOf);
    this.apportionUnrowed(ownerOf);
    this.ownerOf = ownerOf;
    return ownerOf;
  }

  private covered(span: Span): Set<number> {
    const out = new Set<number>();
    this.words.forEach((word, index) => {
      if (!this.isRule(word) && span.distanceTo(word.rect) <= this.touch) out.add(index);
    });
    return out;
  }

  private under(span: Span): Set<number> {
    const out = new Set<number>();
    this.words.forEach((word, index) => {
      if (word.line !== null && span.xLo - this.touch <= word.cx && word.cx <= span.xHi + this.touch) out.add(index);
    });
    return out;
  }

  private counts(words: Iterable<number>): Map<number, number> {
    const counts = new Map<number, number>();
    for (const index of words) {
      const line = this.words[index].line;
      if (line !== null) counts.set(line, (counts.get(line) ?? 0) + 1);
    }
    return counts;
  }

  private lineWidths(): Map<number, number> {
    const extents = new Map<number, [number, number]>();
    for (const word of this.words) {
      if (word.line === null) continue;
      const current = extents.get(word.line);
      extents.set(
        word.line,
        current === undefined ? [word.x0, word.x1] : [Math.min(current[0], word.x0), Math.max(current[1], word.x1)],
      );
    }
    return new Map([...extents.entries()].map(([line, [low, high]]) => [line, high - low]));
  }

  private replaced(span: Span, covered: Set<number>, under: Set<number>, widths: Map<number, number>): Set<number> {
    const across = span.xHi - span.xLo;
    const counts = this.counts(covered);
    const reach = this.counts(under);
    const out = new Set<number>();
    for (const [line, count] of counts) {
      if (across * 2 >= (widths.get(line) ?? 0) && count * 2 >= (reach.get(line) ?? count)) {
        out.add(line);
      }
    }
    return out;
  }

  private apportionUnrowed(ownerOf: Array<number | null>): void {
    const rows = new Map<number, Word[]>();
    ownerOf.forEach((owner, index) => {
      if (owner !== null) {
        if (!rows.has(owner)) rows.set(owner, []);
        rows.get(owner)!.push(this.words[index]);
      }
    });
    this.words.forEach((word, index) => {
      if (ownerOf[index] !== null) return;
      if (this.discounted.has(index)) {
        ownerOf[index] = this.hostRow(word, rows);
      } else if (word.line === null) {
        ownerOf[index] = this.apportion(index, ownerOf);
      }
    });
  }

  private hostRow(word: Word, rows: Map<number, Word[]>): number | null {
    if (!word.height) return null;
    let best = 0;
    let host: number | null = null;
    for (const [owner, words] of rows) {
      let overlap = 0;
      for (const other of words) {
        if (Math.min(word.x1, other.x1) > Math.max(word.x0, other.x0)) {
          overlap = Math.max(overlap, Math.min(word.y1, other.y1) - Math.max(word.y0, other.y0));
        }
      }
      if (overlap / word.height > best) {
        best = overlap / word.height;
        host = owner;
      }
    }
    return best >= 0.5 ? host : null;
  }

  private discountAnnotations(ownerOf: Array<number | null>): void {
    const drawn = new Map<number, Set<number>>();
    ownerOf.forEach((owner, index) => {
      const line = this.words[index].line;
      if (owner !== null && line !== null) {
        if (!drawn.has(line)) drawn.set(line, new Set());
        drawn.get(line)!.add(owner);
      }
    });
    this.words.forEach((word, i) => {
      if (this.isRule(word) || word.height > this.unit) return;
      let near: number[];
      if (word.line === null) {
        near = this.spans
          .map((span, index) => ({ span, index }))
          .filter(({ span }) => span.distanceTo(word.rect) <= this.touch)
          .map(({ index }) => index);
      } else {
        near = [...(drawn.get(word.line) ?? [])].filter((index) => this.annotationReach(index, word));
      }
      if (!near.length) return;
      let stroke = near[0];
      let best = this.spans[stroke].distanceTo(word.rect);
      for (const candidate of near.slice(1)) {
        const distance = this.spans[candidate].distanceTo(word.rect);
        if (distance < best) {
          best = distance;
          stroke = candidate;
        }
      }
      const span = this.spans[stroke];
      let over = false;
      ownerOf.forEach((owner, j) => {
        if (owner !== stroke || j === i) return;
        if (
          this.words[j].line === word.line &&
          Math.min(word.x1, this.words[j].x1) > Math.max(word.x0, this.words[j].x0)
        ) {
          over = true;
        }
      });
      if (over && (word.y1 <= span.yLo || word.y0 >= span.yHi)) {
        ownerOf[i] = null;
        this.discounted.add(i);
      }
    });
  }

  private annotationReach(index: number, word: Word): boolean {
    return this.spans[index].distanceTo(word.rect) <= this.spacing;
  }

  violations(): string[] {
    const ownerOf = this.claimed();
    const problems: string[] = [];
    const claimed = new Map<number, number[]>();
    ownerOf.forEach((owner, index) => {
      if (owner !== null) {
        if (!claimed.has(owner)) claimed.set(owner, []);
        claimed.get(owner)!.push(index);
      }
    });
    this.spans.forEach((span, lineIndex) => {
      const words = claimed.get(lineIndex) ?? [];
      if (!words.length) {
        problems.push(`line ${lineIndex + 1} claims no word`);
        return;
      }
      const readingLines = new Set<number>();
      for (const index of words) {
        const line = this.words[index].line;
        if (line !== null) readingLines.add(line);
      }
      if (readingLines.size > 1) {
        problems.push(
          `line ${lineIndex + 1} merges reading lines [${[...readingLines].sort(compareNumbers).join(", ")}] into one row`,
        );
      }
      if (Math.abs(span.slope) > Claims.MAX_LINE_SLOPE_DEG) {
        problems.push(`line ${lineIndex + 1} runs at ${span.slope.toFixed(1)}°`);
      }
    });
    problems.push(...this.offPage());
    return problems;
  }

  private offPage(): string[] {
    const { width, height } = this.pageSize;
    return this.rows()
      .filter((row) => row.band.x0 < 0 || row.band.y0 < 0 || row.band.x1 > width || row.band.y1 > height)
      .map(
        (row) =>
          `row ${row.number} leaves the page: ${Math.round(row.band.x0)},${Math.round(row.band.y0)}–${Math.round(row.band.x1)},${Math.round(row.band.y1)}`,
      );
  }

  private writingHeight(): number {
    const heights = this.words.map((word) => word.height).sort(compareNumbers);
    return heights[Math.floor(heights.length / 2)];
  }

  private isRule(word: Word): boolean {
    if (word.height <= 0 || word.width < Word.RULE_ASPECT * word.height) return false;
    for (const other of this.words) {
      if (other === word || other.width >= Word.RULE_ASPECT * other.height) continue;
      if (
        other.x1 > word.x0 &&
        other.x0 < word.x1 &&
        -this.spacing <= word.y0 - other.y1 &&
        word.y0 - other.y1 <= this.spacing
      ) {
        return false;
      }
    }
    return true;
  }

  private apportion(index: number, ownerOf: Array<number | null>): number | null {
    const word = this.words[index];
    const neighbours: number[] = [];
    this.words.forEach((_other, candidate) => {
      if (candidate !== index && this.butts(index, candidate)) neighbours.push(candidate);
    });
    if (neighbours.length) {
      let nearer = neighbours[0];
      let gap = this.gap(index, nearer) ?? 0;
      for (const candidate of neighbours.slice(1)) {
        const candidateGap = this.gap(index, candidate) ?? 0;
        if (candidateGap < gap) {
          gap = candidateGap;
          nearer = candidate;
        }
      }
      return ownerOf[nearer];
    }
    const sameBand: number[] = [];
    this.words.forEach((_other, candidate) => {
      if (candidate !== index && ownerOf[candidate] !== null && this.sameLine(index, candidate)) {
        sameBand.push(candidate);
      }
    });
    if (sameBand.length) {
      let nearest = sameBand[0];
      let distance = Math.abs(this.words[nearest].cx - word.cx);
      for (const candidate of sameBand.slice(1)) {
        const candidateDistance = Math.abs(this.words[candidate].cx - word.cx);
        if (candidateDistance < distance) {
          distance = candidateDistance;
          nearest = candidate;
        }
      }
      return ownerOf[nearest];
    }
    return null;
  }

  private gap(index: number, candidate: number): number | null {
    const word = this.words[index];
    const other = this.words[candidate];
    if (Math.min(word.x1, other.x1) <= Math.max(word.x0, other.x0)) return null;
    if (other.y1 <= word.y0) return word.y0 - other.y1;
    if (other.y0 >= word.y1) return other.y0 - word.y1;
    return null;
  }

  private butts(index: number, candidate: number): boolean {
    const gap = this.gap(index, candidate);
    return gap !== null && gap <= Math.max(this.unit / 8, Claims.BUTT_GAP_MIN);
  }

  private sameLine(index: number, candidate: number): boolean {
    const word = this.words[index];
    const other = this.words[candidate];
    if (word.baseline !== null && other.baseline !== null) {
      return Math.abs(other.baseline - word.baseline) <= this.unit / 4;
    }
    return Math.abs(other.cy - word.cy) <= this.unit / 4;
  }
}

export class Rows {
  static readonly FIXTURE = "rows.json";

  readonly words: readonly Word[];
  readonly pageSize: PageSize;

  constructor(words: readonly Word[], pageSize: PageSize) {
    this.words = [...words];
    this.pageSize = pageSize;
  }

  static fromWords(words: readonly Word[], pageSize: PageSize): Rows {
    return new Rows(words, pageSize);
  }

  rows(): Row[] {
    return this.adjust(new RowAdjustments([]));
  }

  static fromTraces(traces: Traces): Rows {
    return new Rows(traces.words, traces.pageSize);
  }

  adjust(adjustments: RowAdjustments): Row[] {
    return new Claims(this.words, adjustments, this.pageSize).rows();
  }

  static validate(traces: Traces): string[] {
    return new Claims(traces.words, traces.adjustments, traces.pageSize).violations();
  }

  validate(traces: Traces): string[] {
    return Rows.validate(traces);
  }

  static toDict(rows: readonly Row[]): { rows: RowWire[] } {
    return { rows: rows.map((row) => row.toDict()) };
  }

  static fromDict(data: unknown): Row[] {
    if (data === null || typeof data !== "object" || Array.isArray(data)) {
      throw new Error("not a Rows (no top-level 'rows' list)");
    }
    const records = (data as Record<string, unknown>).rows;
    if (!Array.isArray(records)) {
      throw new Error("not a Rows (no top-level 'rows' list)");
    }
    return records.map((record) => Row.fromDict(record));
  }
}
