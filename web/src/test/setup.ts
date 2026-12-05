// Shared test setup for the S-002 web app (vitest + jsdom).
//
// Loaded by vite.config.ts as `setupFiles: ["src/test/setup.ts"]` before every
// test file. It (1) extends `expect` with the jest-dom matchers
// (`toBeInTheDocument`, `toHaveTextContent`, ...), (2) extends `expect` with
// jest-axe's `toHaveNoViolations`, and (3) clears the DOM between tests —
// vitest runs without globals, so @testing-library/react does not register its
// auto-cleanup on its own.
import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { toHaveNoViolations } from "jest-axe";
import { afterEach, expect } from "vitest";

// jest-axe exposes its matcher as a jest-style matcher record; vitest's
// `expect.extend` is structurally compatible but the two type signatures are
// not identical, so cast the argument to vitest's own parameter type.
expect.extend(toHaveNoViolations as unknown as Parameters<typeof expect.extend>[0]);

afterEach(() => {
  cleanup();
});

declare module "vitest" {
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  interface Assertion<T = any> {
    toHaveNoViolations(): void;
  }
}