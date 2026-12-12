/**
 * The Cloudflare Turnstile CAPTCHA widget and its thin accessors (S-026 S1).
 *
 * The widget proves a human is on the other end before P3 confirms (R-SEC-5).
 * `TURNSTILE_SITE_KEY` is deploy-configured and starts empty, so local dev and
 * the tests render nothing and never load the remote Cloudflare script. S-012
 * adds the server-side verification and the real keys.
 */

/** The subset of Cloudflare's injected Turnstile API this app calls. */
interface TurnstileApi {
  getResponse?: () => string | undefined;
  reset?: () => void;
}

/** `window.turnstile`, typed; `undefined` before the script has injected it. */
function turnstile(): TurnstileApi | undefined {
  return (window as typeof window & { turnstile?: TurnstileApi }).turnstile;
}

/** The Cloudflare site key; empty until deployment configures it (widget inert). */
export const TURNSTILE_SITE_KEY = "";

/** The remote widget script, injected once per page when a site key is set. */
const TURNSTILE_SCRIPT_SRC = "https://challenges.cloudflare.com/turnstile/v0/api.js";

let scriptInjected = false;

/** Inject the Turnstile script once per page, ahead of the first render. */
function ensureScriptInjected(): void {
  if (scriptInjected) return;
  const script = document.createElement("script");
  script.src = TURNSTILE_SCRIPT_SRC;
  document.head.appendChild(script);
  scriptInjected = true;
}

/** The widget's current token, or `null` before Cloudflare has issued one. */
export function getCaptchaToken(): string | null {
  const token = turnstile()?.getResponse?.();
  return token ? token : null;
}

/** Reset the widget for a fresh challenge (EX-WEB-8 slot-taken retry). */
export function resetCaptcha(): void {
  turnstile()?.reset?.();
}

/**
 * The Turnstile widget. Renders nothing — and loads no remote script — when no
 * site key is configured; otherwise renders the `cf-turnstile` div and injects
 * the script once per page.
 */
export function Turnstile(): JSX.Element | null {
  if (TURNSTILE_SITE_KEY === "") {
    return null;
  }
  ensureScriptInjected();
  return <div className="cf-turnstile" data-sitekey={TURNSTILE_SITE_KEY} />;
}