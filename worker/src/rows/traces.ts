/** One page's correction inputs: its words, drawn lines and pixel size. */

import { PageSize } from "./page_size";
import { RowAdjustments } from "./row_adjustments";
import { Word } from "./word";

export class Traces {
  readonly words: readonly Word[];
  readonly adjustments: RowAdjustments;
  readonly pageSize: PageSize;

  constructor(words: readonly Word[], adjustments: RowAdjustments, pageSize: PageSize) {
    this.words = words;
    this.adjustments = adjustments;
    this.pageSize = pageSize;
  }
}
