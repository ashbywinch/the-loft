/** One line of the review conversation and its prompt rendering. */

import { fillPrompt } from "../prompt_text";
import { REVIEW_TEXTS } from "./prompt_text";

export interface ReviewMessage {
  role: "user" | "assistant" | "system";
  text: string;
  when?: string;
  thinking?: string | null;
}

export function renderHistory(messages: readonly ReviewMessage[]): string {
  const lines: string[] = [];
  for (const message of messages) {
    if (message.role === "user") {
      lines.push(fillPrompt(REVIEW_TEXTS.role_family, { text: message.text }));
    } else {
      if (message.thinking) {
        lines.push(fillPrompt(REVIEW_TEXTS.role_reasoning, { thinking: message.thinking }));
      }
      lines.push(fillPrompt(REVIEW_TEXTS.role_assistant, { text: message.text }));
    }
  }
  return lines.join("\n");
}
