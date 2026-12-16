/** The review prompts, shared with the Python investigator via prompt_text.json. */

import promptText from "./prompt_text.json";

export const REVIEW_SYSTEM_PROMPT = promptText.system;

export const REVIEW_VERDICT_SCHEMA = promptText.verdict;

export const REVIEW_TOOLS_DESC = promptText.tools;
