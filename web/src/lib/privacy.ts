/** Owner privacy-request BFF client (S-023, S5).
 *
 * `searchPrivacy` GETs the EX-WEB-18 search view, `exportPrivacy` fetches the CSV and
 * hands it to the browser as an object-URL download named `customer-data.csv`
 * (EX-WEB-19), and `deletePrivacy` POSTs the delete with the CSRF token (EX-WEB-20).
 * Every call carries a fresh W3C `traceparent` (P-ADR-007); the search and delete go
 * through the shared `bffGet`/`bffPost` so their errors arrive as the typed `BffError`.
 */

import { BFF_BASE, BffError, bffGet, bffPost, newTraceparent } from "./bff";

/** One customer's appointment in the EX-WEB-18 search view. */
export interface PrivacyAppointment {
  reference: string;
  dateTime: string;
  status: string;
  upcoming: boolean;
  name: string;
  phone: string;
  note: string;
}

/** The `/ui/api/privacy/search` view model (EX-WEB-18). */
export interface PrivacySearchView {
  email: string;
  count: number;
  appointments: PrivacyAppointment[];
  canDelete: boolean;
  deleteBlockedReason: string | null;
}

/** The `/ui/api/privacy/delete` notice the O3 screen shows (EX-WEB-20). */
export interface PrivacyDeleteNotice {
  notice: string;
}

/** `GET /ui/api/privacy/search?email=<email>`. */
export function searchPrivacy(email: string): Promise<PrivacySearchView> {
  return bffGet<PrivacySearchView>(`/privacy/search?email=${encodeURIComponent(email)}`);
}

/** `POST /ui/api/privacy/delete`, sending the stored CSRF token (NFR-8). */
export function deletePrivacy(email: string): Promise<PrivacyDeleteNotice> {
  return bffPost<PrivacyDeleteNotice>("/privacy/delete", { email });
}

/**
 * `GET /ui/api/privacy/export?email=<email>`: fetch the CSV and start a browser
 * download named `customer-data.csv`. The response is a raw `text/csv` body (not
 * JSON), so this does its own fetch rather than going through `bffGet`.
 */
export async function exportPrivacy(email: string): Promise<void> {
  const trace = newTraceparent();
  const headers = new Headers();
  headers.set("traceparent", trace.header);

  let response: Response;
  try {
    response = await fetch(`${BFF_BASE}/privacy/export?email=${encodeURIComponent(email)}`, {
      method: "GET",
      headers,
    });
  } catch {
    throw new BffError(0, undefined, trace.traceId.slice(0, 8), {});
  }

  if (!response.ok) {
    let title: string | undefined;
    try {
      const body = (await response.json()) as { title?: unknown };
      if (typeof body.title === "string") title = body.title;
    } catch {
      // A non-JSON error body still surfaces as the BffError below.
    }
    throw new BffError(
      response.status,
      undefined,
      trace.traceId.slice(0, 8),
      {},
      undefined,
      undefined,
      title,
    );
  }

  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = "customer-data.csv";
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}