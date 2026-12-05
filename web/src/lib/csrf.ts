/** In-memory CSRF token store (P-ADR-009, NFR-8).
 *
 * The token lives in a module variable so it survives for the length of a page
 * session but is lost on a full reload. It must never land in `localStorage` or a
 * cookie: `fetchSession` restores it from `GET /ui/api/session` after a reload.
 */

let token = "";

/** Store the CSRF token handed back by `login` or `fetchSession`. */
export function setCsrfToken(value: string): void {
  token = value;
}

/** The stored CSRF token, or `""` when none has been set yet. */
export function getCsrfToken(): string {
  return token;
}
