/** Case- and diacritic-folded text for name and word matching. */

export function fold(text: string): string {
  return text.normalize("NFKD").toLowerCase().replace(/\p{M}/gu, "");
}
