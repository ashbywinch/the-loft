/** The Worker's structured log surface. */

export interface Logger {
  info(message: string): void;
  warn(message: string): void;
  error(message: string): void;
}
