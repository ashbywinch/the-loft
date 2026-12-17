/** The review's items as a searchable word index: every query word must appear. */

import { fold } from "./fold";
import { ReviewItem } from "./review_context";

const TERM_RE = /[\p{L}\p{N}]+(?:'[\p{L}\p{N}]+)*/gu;
const OPERATORS = new Set(["and", "or", "not", "near"]);

export class ItemSearch {
  private readonly postings = new Map<string, Map<string, number>>();
  private readonly lengths = new Map<string, number>();
  private readonly order = new Map<string, number>();
  private readonly raw: readonly ReviewItem[];

  constructor(items: readonly ReviewItem[]) {
    this.raw = items;
    items.forEach((item, index) => {
      const text = `${item.title} ${item.story} ${item.transcription}`;
      const tokens = fold(text).match(TERM_RE) ?? [];
      this.lengths.set(item.id, Math.max(tokens.length, 1));
      this.order.set(item.id, index);
      for (const term of tokens) {
        let postings = this.postings.get(term);
        if (!postings) {
          postings = new Map();
          this.postings.set(term, postings);
        }
        postings.set(item.id, (postings.get(item.id) ?? 0) + 1);
      }
    });
  }

  static terms(query: string): string[] {
    const seen = new Set<string>();
    const out: string[] = [];
    for (const term of fold(query).match(TERM_RE) ?? []) {
      if (!OPERATORS.has(term) && !seen.has(term)) {
        seen.add(term);
        out.push(term);
      }
    }
    return out;
  }

  search(query: string, limit = 5): string[] {
    return this.searchTerms(ItemSearch.terms(query), limit);
  }

  searchTerms(terms: readonly string[], limit = 5): string[] {
    if (!terms.length) {
      return [];
    }
    const postings: Array<Map<string, number>> = [];
    for (const term of terms) {
      const found = this.postings.get(term);
      if (!found) {
        return [];
      }
      postings.push(found);
    }
    let candidates = new Set(postings[0].keys());
    for (const found of postings.slice(1)) {
      candidates = new Set([...candidates].filter((id) => found.has(id)));
    }
    if (!candidates.size) {
      return [];
    }
    const ranked = [...candidates].sort((left, right) => {
      const leftCount = postings.reduce((sum, found) => sum + (found.get(left) ?? 0), 0);
      const rightCount = postings.reduce((sum, found) => sum + (found.get(right) ?? 0), 0);
      if (leftCount !== rightCount) return rightCount - leftCount;
      const leftLength = this.lengths.get(left) ?? 0;
      const rightLength = this.lengths.get(right) ?? 0;
      if (leftLength !== rightLength) return rightLength - leftLength;
      return (this.order.get(left) ?? 0) - (this.order.get(right) ?? 0);
    });
    return ranked.slice(0, limit);
  }

  items(): readonly ReviewItem[] {
    return this.raw;
  }
}
