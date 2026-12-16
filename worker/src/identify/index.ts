/** The identification package: the TS port of pipeline/identify/identifier.py. */

export { Identification, IdentificationError, Identifier, Mention, identify } from "./identify";
export type { IdentifyItem, MentionInit } from "./identify";
export { IDENTIFIER_SYSTEM_PROMPT } from "./identifier_prompt";
export { Knowledge } from "./knowledge";
export type { RecordMap } from "./knowledge";
export { surfacingQuote } from "./surfacing";
