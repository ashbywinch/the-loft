/** One step of an investigation's trace: the model's turn, its reasoning, and a tool call's wire. */

export interface TraceStepDict {
  model: string;
  reasoning: string;
  tool?: string;
  args?: Record<string, unknown>;
  result?: unknown;
}

export class TraceStep {
  readonly model: string;
  readonly reasoning: string;
  readonly tool: string;
  readonly args: Record<string, unknown>;
  readonly result: unknown;

  constructor(model: string, reasoning: string, tool = "", args: Record<string, unknown> = {}, result: unknown = null) {
    this.model = model;
    this.reasoning = reasoning;
    this.tool = tool;
    this.args = args;
    this.result = result;
  }

  static fromDict(raw: Record<string, unknown>): TraceStep {
    const args =
      raw.args !== null && typeof raw.args === "object" && !Array.isArray(raw.args)
        ? (raw.args as Record<string, unknown>)
        : {};
    return new TraceStep(
      String(raw.model ?? ""),
      String(raw.reasoning ?? ""),
      String(raw.tool ?? ""),
      { ...args },
      raw.result ?? null,
    );
  }

  toDict(): TraceStepDict {
    const out: TraceStepDict = { model: this.model, reasoning: this.reasoning };
    if (this.tool) {
      out.tool = this.tool;
      out.args = this.args;
      out.result = this.result;
    }
    return out;
  }
}
