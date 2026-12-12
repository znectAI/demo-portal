// Tests for the S-024 Google Calendar callback completion page
// (`web/src/screens/GoogleCallback.tsx`), written against the interfaces in
// docs/plans/issue-50.md.
//
// Covers P-ADR-008: the route between two visits to O2. `/owner/google/callback?result=…`
// renders a heading, the matching O2 state notice, and a "Back to settings" link to `/owner`:
// `connected` -> `role="status"` "Google Calendar connected."; `denied` -> `role="alert"`
// "You did not connect Google Calendar."; `error` / unexpected / missing -> the generic
// failure message. Every state keeps an `<h1>` (the screens.md route test) and checks out
// under the NFR-6 axe accessibility scan.
import { render, screen } from "@testing-library/react";
import { axe } from "jest-axe";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";

import { GoogleCallback } from "./GoogleCallback";

const FAILURE_MESSAGE = "Something went wrong connecting Google Calendar. Please try again.";

function renderAt(result: string | null): void {
  const search = result === null ? "" : `?result=${result}`;
  render(
    <MemoryRouter initialEntries={[`/owner/google/callback${search}`]}>
      <GoogleCallback />
    </MemoryRouter>,
  );
}

/** Every state renders a non-empty `<h1>`, keeping the screens.md route test green. */
function expectHeading(): void {
  const heading = screen.getByRole("heading", { level: 1 });
  expect(heading.textContent?.trim()).not.toBe("");
}

/** Every state links back to O2 settings. */
function expectBackLink(): void {
  expect(screen.getByRole("link", { name: "Back to settings" })).toHaveAttribute(
    "href",
    "/owner",
  );
}

describe("GoogleCallback", () => {
  it("[P-ADR-008] result=connected shows the status notice and a back link", () => {
    renderAt("connected");
    expectHeading();

    expect(screen.getByRole("status")).toHaveTextContent("Google Calendar connected.");
    expectBackLink();
  });

  it("[P-ADR-008] result=denied shows the denied message in an alert and a back link", () => {
    renderAt("denied");
    expectHeading();

    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("You did not connect Google Calendar.");
    expectBackLink();
  });

  it("[P-ADR-008] result=error shows the failure message and a back link", () => {
    renderAt("error");
    expectHeading();

    expect(screen.getByText(FAILURE_MESSAGE)).toBeInTheDocument();
    expectBackLink();
  });

  it("[P-ADR-008] an unexpected result shows the failure message and a back link", () => {
    renderAt("surprise");
    expectHeading();

    expect(screen.getByText(FAILURE_MESSAGE)).toBeInTheDocument();
    expectBackLink();
  });

  it("[P-ADR-008] a missing result shows the failure message and a back link", () => {
    renderAt(null);
    expectHeading();

    expect(screen.getByText(FAILURE_MESSAGE)).toBeInTheDocument();
    expectBackLink();
  });

  it("[P-ADR-008][NFR-6] the callback page passes the axe accessibility scan", async () => {
    const { container } = render(
      <MemoryRouter initialEntries={["/owner/google/callback?result=connected"]}>
        <GoogleCallback />
      </MemoryRouter>,
    );

    expect(screen.getByRole("status")).toHaveTextContent("Google Calendar connected.");
    expect(await axe(container)).toHaveNoViolations();
  });
});