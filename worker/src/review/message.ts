/** One line of the review conversation and its prompt rendering. */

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
      lines.push(`[family] ${message.text}`);
    } else {
      if (message.thinking) {
        lines.push(`[assistant reasoning] ${message.thinking}`);
      }
      lines.push(`[assistant] ${message.text}`);
    }
  }
  return lines.join("\n");
}
