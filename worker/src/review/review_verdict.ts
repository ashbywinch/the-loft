/** One review turn's verdict: relevance, contradiction, confidence, findings and the next question. */

import { fillPrompt } from "../prompt_text";
import { Contradiction } from "./contradiction";
import { Finding } from "./finding";
import { ReviewMessage, renderHistory } from "./message";
import { REVIEW_TEXTS } from "./prompt_text";
import { TraceStep } from "./trace_step";
import type { TraceStepDict } from "./trace_step";

export const BOOLEAN_VALUES = new Set(["true", "false"]);
export const CONFIDENCE_VALUES = new Set([
  "definitely",
  "think_so",
  "dont_know",
  "think_not",
  "definitely_not",
  "unclear",
]);

const VERDICT_KEYS = new Set([
  "relevant",
  "contradiction",
  "confidence",
  "note",
  "findings",
  "question",
  "raw",
  "trace",
  "prompt",
  "final_prompt",
]);

export interface ReviewVerdictWire {
  relevant: string;
  contradiction: { found: string; detail: string };
  confidence: string;
  note: string;
  findings: Array<{ text: string; item_id: string | null }>;
  question: string;
  raw: string;
  trace: TraceStepDict[];
  prompt: string;
  final_prompt: string;
  [key: string]: unknown;
}

export class ReviewVerdict {
  readonly relevant: string;
  readonly contradiction: Contradiction;
  readonly confidence: string;
  readonly note: string;
  readonly findings: readonly Finding[];
  readonly question: string;
  readonly raw: string;
  readonly trace: readonly TraceStep[];
  readonly prompt: string;
  readonly finalPrompt: string;
  readonly extra: Record<string, unknown>;

  constructor(
    init: {
      relevant?: string;
      contradiction?: Contradiction;
      confidence?: string;
      note?: string;
      findings?: readonly Finding[];
      question?: string;
      raw?: string;
      trace?: readonly TraceStep[];
      prompt?: string;
      finalPrompt?: string;
      extra?: Record<string, unknown>;
    } = {},
  ) {
    this.relevant = init.relevant ?? "";
    this.contradiction = init.contradiction ?? new Contradiction();
    this.confidence = init.confidence ?? "";
    this.note = init.note ?? "";
    this.findings = init.findings ?? [];
    this.question = init.question ?? "";
    this.raw = init.raw ?? "";
    this.trace = init.trace ?? [];
    this.prompt = init.prompt ?? "";
    this.finalPrompt = init.finalPrompt ?? "";
    this.extra = init.extra ?? {};
  }

  get complete(): boolean {
    return (
      BOOLEAN_VALUES.has(this.relevant) &&
      BOOLEAN_VALUES.has(this.contradiction.found) &&
      CONFIDENCE_VALUES.has(this.confidence)
    );
  }

  rendered(): string {
    const parts: string[] = [];
    if (this.findings.length) {
      parts.push(REVIEW_TEXTS.documents_show + this.findings.map((finding) => finding.text).join(" "));
    }
    if (this.question) {
      parts.push(this.question);
    }
    return parts.join(" ");
  }

  withRun(raw: string, trace: readonly TraceStep[], prompt: string, finalPrompt: string): ReviewVerdict {
    return new ReviewVerdict({
      relevant: this.relevant,
      contradiction: this.contradiction,
      confidence: this.confidence,
      note: this.note,
      findings: this.findings,
      question: this.question,
      raw,
      trace,
      prompt,
      finalPrompt,
      extra: this.extra,
    });
  }

  toMessage(text: string): ReviewMessage {
    return {
      role: "assistant",
      text,
      when: "",
      thinking: JSON.stringify(this.trace.map((step) => step.toDict())),
    };
  }

  evidence(system = ""): string {
    const parts: string[] = [];
    if (system) {
      parts.push(fillPrompt(REVIEW_TEXTS.evidence_system, { system }));
    }
    parts.push(fillPrompt(REVIEW_TEXTS.evidence_prompt, { prompt: this.finalPrompt || this.prompt }));
    parts.push(fillPrompt(REVIEW_TEXTS.evidence_answer, { answer: renderHistory([this.toMessage(this.rendered())]) }));
    return parts.join("\n\n");
  }

  static fromDict(raw: Record<string, unknown>): ReviewVerdict {
    const contradictionRaw =
      raw.contradiction !== null && typeof raw.contradiction === "object" && !Array.isArray(raw.contradiction)
        ? (raw.contradiction as Record<string, unknown>)
        : {};
    const rawFindings = Array.isArray(raw.findings) ? raw.findings : [];
    const rawTrace = Array.isArray(raw.trace) ? raw.trace : [];
    const extra: Record<string, unknown> = {};
    for (const [key, value] of Object.entries(raw)) {
      if (!VERDICT_KEYS.has(key)) {
        extra[key] = value;
      }
    }
    return new ReviewVerdict({
      relevant: String(raw.relevant ?? "")
        .trim()
        .toLowerCase(),
      contradiction: Contradiction.fromDict(contradictionRaw),
      confidence: String(raw.confidence ?? "")
        .trim()
        .toLowerCase(),
      note: String(raw.note ?? "").trim(),
      findings: rawFindings.map((entry) => Finding.fromValue(entry)).filter((finding) => finding.text.length > 0),
      question: String(raw.question ?? "").trim(),
      raw: String(raw.raw ?? ""),
      trace: rawTrace
        .filter(
          (step): step is Record<string, unknown> => step !== null && typeof step === "object" && !Array.isArray(step),
        )
        .map((step) => TraceStep.fromDict(step)),
      prompt: String(raw.prompt ?? ""),
      finalPrompt: String(raw.final_prompt ?? ""),
      extra,
    });
  }

  toDict(): ReviewVerdictWire {
    return {
      ...this.extra,
      relevant: this.relevant,
      contradiction: this.contradiction.toDict(),
      confidence: this.confidence,
      note: this.note,
      findings: this.findings.map((finding) => finding.toDict()),
      question: this.question,
      raw: this.raw,
      trace: this.trace.map((step) => step.toDict()),
      prompt: this.prompt,
      final_prompt: this.finalPrompt,
    };
  }
}
