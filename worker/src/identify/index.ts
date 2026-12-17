/** The identification package: the document pass, surfacing quote and claim walk. */

export { Identification, IdentificationError, Identifier, Mention, identify } from "./identify";
export type { IdentifyItem, MentionInit } from "./identify";
export { IDENTIFIER_SYSTEM_PROMPT } from "./identifier_prompt";
export { Knowledge } from "./knowledge";
export type { RecordMap } from "./knowledge";
export { surfacingQuote } from "./surfacing";
export { Claim, ClaimQueue, DocumentClaims, DocumentRecords } from "./document_claims";
export type {
  Assertion,
  ClaimDetail,
  ClaimDisposition,
  ClaimIdentification,
  ClaimQuestions,
  DocumentClaimsItem,
  DocumentRecord,
  EntityRef,
  Evidence,
} from "./document_claims";
