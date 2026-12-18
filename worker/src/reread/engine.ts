/** The remote re-read engine: TS row adjustment plus a VLM read of the view image. */

import { ModelVisionClient } from "../model_client";
import { PageSize, Row, RowAdjustments, Rows, Word } from "../rows";
import { parseRereadAnswer } from "./answer";
import { RereadPrompt } from "./prompt";

export class RereadInputError extends Error {}

function isJsonObject(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

export interface RereadResult {
  rows: readonly Row[];
  pageSize: PageSize;
  texts: Record<string, string>;
}

export class RereadEngine {
  constructor(private readonly model: ModelVisionClient) {}

  private prepare(readingRaw: unknown, adjustments: RowAdjustments): { rows: Row[]; pageSize: PageSize } {
    if (!isJsonObject(readingRaw)) {
      throw new RereadInputError("the page has no published reading");
    }
    let pageSize: PageSize;
    try {
      pageSize = PageSize.fromDict(readingRaw);
    } catch (error) {
      throw new RereadInputError(
        `the published reading has no usable page size: ${error instanceof Error ? error.message : String(error)}`,
      );
    }
    const rawWords = readingRaw.words;
    if (!Array.isArray(rawWords) || rawWords.length === 0) {
      throw new RereadInputError("the published reading has no words to re-read");
    }
    const words: Word[] = rawWords.map((record, index) => {
      try {
        return Word.fromDict(record);
      } catch (error) {
        throw new RereadInputError(
          `published word ${index} is invalid: ${error instanceof Error ? error.message : String(error)}`,
        );
      }
    });
    const rows = Rows.fromWords(words, pageSize).adjust(adjustments);
    if (!rows.length) {
      throw new RereadInputError("the correction produced no rows to re-read");
    }
    return { rows, pageSize };
  }

  async read(readingRaw: unknown, adjustments: RowAdjustments, imageDataUrl: string): Promise<RereadResult> {
    const { rows, pageSize } = this.prepare(readingRaw, adjustments);
    const answer = await this.model.vision(RereadPrompt.SYSTEM, RereadPrompt.user(rows, pageSize), imageDataUrl);
    const texts = parseRereadAnswer(answer, rows.length);
    return { rows, pageSize, texts };
  }
}
