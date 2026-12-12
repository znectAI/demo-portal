// Tests for the Cloudflare Turnstile widget and its helpers
// (`web/src/components/Turnstile.tsx`), written against the interfaces in
// docs/plans/issue-70.md (S1).
//
// This story only renders the CAPTCHA and hands its token to P3; S-012 adds the
// server-side verification. `TURNSTILE_SITE_KEY` starts empty so local dev and the
// tests render nothing and never load the remote `challenges.cloudflare.com` script.
// `getCaptchaToken` and `resetCaptcha` are thin wrappers over the injected
// `window.turnstile`, so the tests drive them through that global.
import { render } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { TURNSTILE_SITE_KEY, Turnstile, getCaptchaToken, resetCaptcha } from "./Turnstile";

/** The subset of Cloudflare's injected API this story's helpers touch. */
type TurnstileApi = {
  getResponse?: () => string | undefined;
  reset?: () => void;
};

function setTurnstile(api: TurnstileApi | undefined): void {
  const win = window as unknown as { turnstile?: TurnstileApi };
  if (api === undefined) {
    delete win.turnstile;
  } else {
    win.turnstile = api;
  }
}

beforeEach(() => {
  setTurnstile(undefined);
  document.head
    .querySelectorAll('script[src*="challenges.cloudflare.com"]')
    .forEach((node) => node.remove());
});

describe("Turnstile", () => {
  it("defaults TURNSTILE_SITE_KEY to empty so dev/tests never load the remote script", () => {
    expect(TURNSTILE_SITE_KEY).toBe("");
  });

  it("renders nothing (and injects no script) without a configured site key", () => {
    const { container } = render(<Turnstile />);

    expect(container).toBeEmptyDOMElement();
    expect(
      document.querySelector('script[src*="challenges.cloudflare.com"]'),
    ).toBeNull();
  });

  it("getCaptchaToken returns null when window.turnstile is absent", () => {
    expect(getCaptchaToken()).toBeNull();
  });

  it("getCaptchaToken returns null when the widget returns an empty response", () => {
    setTurnstile({ getResponse: () => "" });
    expect(getCaptchaToken()).toBeNull();
  });

  it("getCaptchaToken returns the widget's token", () => {
    setTurnstile({ getResponse: () => "captcha-token-123" });
    expect(getCaptchaToken()).toBe("captcha-token-123");
  });

  it("resetCaptcha is a no-op when window.turnstile is absent", () => {
    expect(() => resetCaptcha()).not.toThrow();
  });

  it("resetCaptcha calls the widget's reset", () => {
    const reset = vi.fn();
    setTurnstile({ reset });
    resetCaptcha();
    expect(reset).toHaveBeenCalledOnce();
  });
});