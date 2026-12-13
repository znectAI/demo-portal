/// <reference types="vite/client" />
// Tests for the S2 kit stylesheet (`web/src/styles/booking.css`), written against the
// interfaces in docs/plans/issue-94.md.
//
// Covers the font side of AC5: the trimmed kit CSS uses only the fallback font stacks
// (Georgia for the serif, the system sans-serif stack for the sans) and loads nothing
// from another site — no `@import`, no `@font-face` and no `url(...)`.
import { describe, expect, it } from "vitest";

import css from "./booking.css?raw";

describe("booking.css", () => {
  it("AC5 maps to the fallback font stacks only (no web-font family names)", () => {
    expect(css).toContain("Georgia");
    expect(css).toMatch(/sans-serif/);
    expect(css).not.toContain("'Inter'");
    expect(css).not.toContain("'Fraunces'");
  });

  it("AC5 loads nothing from another site", () => {
    expect(css).not.toContain("@import");
    expect(css).not.toContain("@font-face");
    expect(css).not.toContain("url(");
  });

  it("AC5 keeps the kit accent colour", () => {
    expect(css).toContain("#1d63c9");
  });
});