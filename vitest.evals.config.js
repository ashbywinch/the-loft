import { defineConfig } from 'vitest/config';

// The Worker real-model evals: selected by `make evals`, never by `make test`.
export default defineConfig({
  test: {
    environment: 'node',
    include: ['worker/evals/**/*.eval.test.ts'],
    testTimeout: 600000,
    hookTimeout: 1800000,
    fileParallelism: false,
  },
});
