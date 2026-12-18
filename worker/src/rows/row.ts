/** One row of writing: its words, exact band, text and trust stage. */

import { finiteNumber } from "./numeric";
import { Rectangle } from "./rectangle";
import { Word } from "./word";

const ROW_FIELDS = ["id", "kind", "number", "word_boxes", "band"] as const;

export interface RowWire {
  id: string;
  kind: string;
  number: number;
  word_boxes: Array<Record<string, unknown>>;
  band: Record<string, unknown>;
  text: string;
  stage: string;
}

export class Row {
  static readonly STAGES = ["", "raw", "guess", "confirmed"] as const;

  readonly id: string;
  readonly kind: string;
  readonly number: number;
  readonly wordBoxes: readonly Word[];
  readonly band: Rectangle;
  readonly text: string;
  readonly stage: string;

  constructor(init: {
    id: string;
    kind: string;
    number: number;
    wordBoxes: readonly Word[];
    band: Rectangle;
    text?: string;
    stage?: string;
  }) {
    const stage = init.stage ?? "";
    if (!(Row.STAGES as readonly string[]).includes(stage)) {
      throw new Error(`a row's stage '${stage}' is not one of [${[...Row.STAGES].sort().join(", ")}]`);
    }
    this.id = init.id;
    this.kind = init.kind;
    this.number = init.number;
    this.wordBoxes = init.wordBoxes;
    this.band = init.band;
    this.text = init.text ?? "";
    this.stage = stage;
  }

  static fromDict(raw: unknown): Row {
    if (raw === null || typeof raw !== "object" || Array.isArray(raw)) {
      throw new Error("a row record is not an object");
    }
    const value = raw as Record<string, unknown>;
    const missing = ROW_FIELDS.filter((key) => !(key in value));
    if (missing.length) {
      throw new Error(`a row record is missing [${missing.sort().join(", ")}]`);
    }
    const text = value.text ?? "";
    if (typeof text !== "string") {
      throw new Error("a row's text is a string");
    }
    const number = finiteNumber(value.number, "number");
    if (!Number.isInteger(number)) {
      throw new Error(`number must be an integer: ${String(value.number)}`);
    }
    const rawBoxes = value.word_boxes;
    if (!Array.isArray(rawBoxes)) {
      throw new Error("a row's word_boxes must be a list");
    }
    return new Row({
      id: String(value.id),
      kind: String(value.kind),
      number,
      wordBoxes: rawBoxes.map((record, index) => {
        try {
          const box = Rectangle.fromDict(record);
          return new Word(box.x0, box.y0, box.x1, box.y1);
        } catch (error) {
          throw new Error(`word_boxes[${index}]: ${error instanceof Error ? error.message : String(error)}`);
        }
      }),
      band: (() => {
        try {
          return Rectangle.fromDict(value.band);
        } catch (error) {
          throw new Error(`band: ${error instanceof Error ? error.message : String(error)}`);
        }
      })(),
      text,
      stage: String(value.stage ?? ""),
    });
  }

  toDict(): RowWire {
    return {
      id: this.id,
      kind: this.kind,
      number: this.number,
      word_boxes: this.wordBoxes.map((word) => word.rect.toDict()),
      band: this.band.toDict(),
      text: this.text,
      stage: this.stage,
    };
  }

  tintRects(): Rectangle[] {
    const boxes = [...this.wordBoxes].map((word) => word.rect).sort((left, right) => left.x0 - right.x0);
    const bands: Rectangle[] = [];
    for (let index = 0; index + 1 < boxes.length; index += 1) {
      bands.push(boxes[index].joinBand(boxes[index + 1]));
    }
    return [...boxes, ...bands];
  }
}
