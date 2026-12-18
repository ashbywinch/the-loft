/** Numeric validation for the row records' wire input. */

export function finiteNumber(value: unknown, what: string): number {
  if (typeof value !== "number" || !Number.isFinite(value)) {
    throw new Error(`${what} must be a finite number: ${String(value)}`);
  }
  return value;
}

export function optionalFiniteNumber(value: unknown, what: string): number | null {
  if (value === null || value === undefined) return null;
  return finiteNumber(value, what);
}
