/** The Worker's model client: OpenAI-compatible chat and vision completions through the AI Gateway. */

import { jsonObject, JsonObjectError } from "./json_object";

export interface ChatOptions {
  reasoning?: boolean;
}

export interface ModelChatClient {
  readonly lastReasoning: string | null | undefined;
  chat(system: string, user: string, options?: ChatOptions): Promise<string>;
}

export interface ModelVisionClient {
  vision(system: string, user: string, imageDataUrl: string, options?: ChatOptions): Promise<string>;
}

export interface ModelClientConfig {
  baseUrl: string;
  apiKey: string;
  model?: string;
  maxTokens?: number;
  fresh?: boolean;
}

export class ModelError extends Error {}

function parseAnswerFromReasoning(reasoning: string, enabled: boolean): string | null {
  if (!enabled || !reasoning) {
    return null;
  }
  try {
    jsonObject(reasoning);
    return reasoning;
  } catch (error) {
    if (error instanceof JsonObjectError) {
      return null;
    }
    throw error;
  }
}

export class ModelClient implements ModelChatClient, ModelVisionClient {
  static readonly DEFAULT_MODEL = "dynamic/fallback2";
  static readonly MAX_RETRIES = 2;
  static readonly RETRYABLE_STATUSES = new Set([429, 500, 502, 503, 529]);
  static readonly REASONING_REFUSED_STATUSES = new Set([400, 422]);

  private reasoning: string = "";
  private readonly model: string;
  private readonly maxTokens: number;
  private readonly baseUrl: string;
  private readonly apiKey: string;
  private readonly fresh: boolean;

  constructor(
    config: ModelClientConfig,
    private readonly fetchImpl: typeof fetch,
    private readonly sleep: (ms: number) => Promise<void> = (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
    private readonly warn: (message: string) => void = (message) => console.warn(message),
  ) {
    if (!config.baseUrl.trim()) {
      throw new ModelError("the AI gateway base URL is not configured");
    }
    if (!config.apiKey.trim()) {
      throw new ModelError("the AI gateway token is not configured");
    }
    this.baseUrl = config.baseUrl.trim().replace(/\/+$/, "");
    this.apiKey = config.apiKey.trim();
    this.model = config.model?.trim() || ModelClient.DEFAULT_MODEL;
    this.maxTokens = config.maxTokens ?? 3000;
    this.fresh = Boolean(config.fresh);
  }

  get lastReasoning(): string {
    return this.reasoning;
  }

  async chat(system: string, user: string, options: ChatOptions = {}): Promise<string> {
    const reasoning = Boolean(options.reasoning);
    return this.complete({
      model: this.model,
      messages: [
        { role: "system", content: system },
        { role: "user", content: user },
      ],
      temperature: reasoning ? 0.3 : 0,
      max_tokens: reasoning ? 16000 : this.maxTokens,
      reasoning: { enabled: reasoning },
      response_format: { type: "json_object" },
    });
  }

  async vision(system: string, user: string, imageDataUrl: string, options: ChatOptions = {}): Promise<string> {
    const reasoning = Boolean(options.reasoning);
    return this.complete({
      model: this.model,
      messages: [
        { role: "system", content: system },
        {
          role: "user",
          content: [
            { type: "text", text: user },
            { type: "image_url", image_url: { url: imageDataUrl } },
          ],
        },
      ],
      temperature: reasoning ? 0.3 : 0,
      max_tokens: reasoning ? 16000 : this.maxTokens,
      reasoning: { enabled: reasoning },
      response_format: { type: "json_object" },
    });
  }

  private async complete(initial: Record<string, unknown>): Promise<string> {
    let payload = initial;
    let attempts = 0;
    let freshSampleTaken = false;
    let skipCache = this.fresh;
    while (true) {
      let response: Response;
      try {
        const headers: Record<string, string> = {
          "Content-Type": "application/json",
          Authorization: `Bearer ${this.apiKey}`,
          "cf-aig-max-attempts": "0",
        };
        if (skipCache) {
          headers["cf-aig-skip-cache"] = "true";
        }
        response = await this.fetchImpl(`${this.baseUrl}/chat/completions`, {
          method: "POST",
          headers,
          body: JSON.stringify(payload),
        });
      } catch (error) {
        if (attempts < ModelClient.MAX_RETRIES) {
          attempts += 1;
          skipCache = true;
          await this.sleep(1500 * attempts);
          continue;
        }
        throw new ModelError(`model API request failed: ${String(error)}`);
      }
      let bodyText: string;
      try {
        bodyText = await response.text();
      } catch (error) {
        if (attempts < ModelClient.MAX_RETRIES) {
          attempts += 1;
          skipCache = true;
          await this.sleep(1500 * attempts);
          continue;
        }
        throw new ModelError(`model API response could not be read: ${String(error)}`);
      }
      if (!response.ok) {
        if (ModelClient.RETRYABLE_STATUSES.has(response.status) && attempts < ModelClient.MAX_RETRIES) {
          attempts += 1;
          skipCache = true;
          await this.sleep(1500 * attempts);
          continue;
        }
        if (ModelClient.REASONING_REFUSED_STATUSES.has(response.status) && payload.reasoning !== undefined) {
          this.warn(
            `model ${this.model} rejected the reasoning params (HTTP ${response.status}); retrying without them`,
          );
          const next = { ...payload };
          delete next.reasoning;
          next.temperature = 0;
          payload = next;
          skipCache = true;
          continue;
        }
        throw new ModelError(`model API error ${response.status}: ${bodyText.slice(0, 200)}`);
      }
      let parsed: Record<string, unknown>;
      try {
        parsed = JSON.parse(bodyText) as Record<string, unknown>;
      } catch {
        if (attempts >= ModelClient.MAX_RETRIES) {
          throw new ModelError(
            `API answered HTTP ${response.status} with no JSON (${bodyText.length} bytes): ${bodyText.slice(0, 200)}`,
          );
        }
        attempts += 1;
        skipCache = true;
        await this.sleep(1500 * attempts);
        continue;
      }
      const choices = Array.isArray(parsed.choices) ? parsed.choices : [];
      const choice =
        choices.length && choices[0] && typeof choices[0] === "object" ? (choices[0] as Record<string, unknown>) : {};
      const message =
        choice.message && typeof choice.message === "object" ? (choice.message as Record<string, unknown>) : {};
      const rawReasoning = message.reasoning ?? message.reasoning_content ?? "";
      const reasoningText = String(rawReasoning ?? "");
      const content = typeof message.content === "string" ? message.content : "";
      const finishReason = String(choice.finish_reason ?? "");
      const reasoningRequested =
        payload.reasoning !== undefined && Boolean((payload.reasoning as Record<string, unknown>).enabled);
      this.reasoning = reasoningText;
      if (reasoningRequested && !reasoningText) {
        this.warn(`model ${this.model} served no reasoning for a reasoning request`);
      }
      if (content.trim()) {
        return content;
      }
      if (reasoningRequested && finishReason === "length" && !freshSampleTaken) {
        this.warn("chat: reasoning burned the output budget (finish_reason=length) — retrying on a fresh sample");
        payload = { ...payload, temperature: 0.5 };
        freshSampleTaken = true;
        skipCache = true;
        continue;
      }
      if (finishReason === "stop" || finishReason === "error") {
        const recovered = parseAnswerFromReasoning(reasoningText, reasoningRequested);
        if (recovered !== null) {
          this.warn(`chat: empty content with finish_reason=${finishReason} — recovering the reasoning answer`);
          return recovered;
        }
      }
      if (attempts >= ModelClient.MAX_RETRIES) {
        throw new ModelError(`empty response from API (finish_reason=${finishReason || "n/a"})`);
      }
      attempts += 1;
      skipCache = true;
      await this.sleep(1500 * attempts);
    }
  }
}
