/** The review prompt texts, loaded once from the shared JSON prompt file. */

import { PROMPT_TEXTS } from "../prompt_text";

export const REVIEW_TEXTS = PROMPT_TEXTS.review;

export const REVIEW_SYSTEM_PROMPT = REVIEW_TEXTS.system;

export const REVIEW_VERDICT_SCHEMA = REVIEW_TEXTS.verdict;

export const REVIEW_TOOLS_DESC = REVIEW_TEXTS.tools;
