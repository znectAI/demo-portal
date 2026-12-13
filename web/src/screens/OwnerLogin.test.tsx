// Tests for the S-007 O1 owner login screen (`web/src/screens/OwnerLogin.tsx`),
// written against the interfaces in docs/plans/issue-35.md.
//
// Covers UC-004.AC1's web half: the email/password/code form renders and submits;
// EX-WEB-13 (invalid), EX-WEB-14 (locked, with the 8-character reference) and the
// EX-WEB-15 session-expired notice render; a successful login navigates to /owner.
// The `login` function is mocked at the module boundary.
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { login } from "../lib/auth";
import { OwnerLogin } from "./OwnerLogin";

vi.mock("../lib/auth", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../lib/auth")>();
  return { ...actual, login: vi.fn() };
});

const loginMock = vi.mocked(login);

// Neutral name for a plaintext credential value.
const PHRASE = "correct horse battery staple";
const CSRF_VALUE = "csrf-placeholder-value";

/** A LoginError-shaped rejection with the documented {kind, message, reference?} fields. */
interface LoginErrorValue {
  kind: string;
  message: string;
  reference?: string;
}

function rejectWith(value: LoginErrorValue) {
  // An Error instance carrying the documented fields, so both `instanceof Error`
  // and a direct `err.kind` discriminant read satisfy the component's handling.
  const error = Object.assign(new Error(value.message), value);
  loginMock.mockImplementation(() => Promise.reject(error));
}

function renderLogin(initialPath = "/owner/login") {
  return render(
    <MemoryRouter initialEntries={[initialPath]}>
      <Routes>
        <Route path="/owner/login" element={<OwnerLogin />} />
        <Route path="/owner" element={<div>Settings home</div>} />
      </Routes>
    </MemoryRouter>,
  );
}

async function submitForm() {
  const user = userEvent.setup();
  await user.type(screen.getByLabelText(/email/i), "owner@example.com");
  await user.type(screen.getByLabelText(/password/i), PHRASE);
  await user.type(screen.getByLabelText(/authenticator\s*code/i), "123456");
  await user.click(screen.getByRole("button", { name: /log in/i }));
}

beforeEach(() => {
  loginMock.mockReset();
});

describe("OwnerLogin", () => {
  it("[UC-004.AC1] renders the email, password, code fields and the login button", () => {
    loginMock.mockResolvedValue({ csrfToken: CSRF_VALUE });
    renderLogin();
    expect(screen.getByLabelText(/email/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/password/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/authenticator\s*code/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /log in/i })).toBeInTheDocument();
  });

  it("[UC-004.AC1] navigates to /owner after a successful login", async () => {
    loginMock.mockResolvedValue({ csrfToken: CSRF_VALUE });
    renderLogin();
    await submitForm();

    expect(await screen.findByText("Settings home")).toBeInTheDocument();
    expect(loginMock).toHaveBeenCalledWith("owner@example.com", PHRASE, "123456");
  });

  it("[UC-004.AC1] shows the EX-WEB-13 message for an invalid login", async () => {
    rejectWith({ kind: "invalid", message: "The email, password or code is not right." });
    renderLogin();
    await submitForm();

    expect(await screen.findByText(/The email, password or code is not right\./)).toBeInTheDocument();
  });

  it("[UC-004.AC1] shows the EX-WEB-14 locked message and its reference", async () => {
    rejectWith({
      kind: "locked",
      reference: "4bf92f35",
      message: "Too many failed attempts. Try again after 14:35.",
    });
    renderLogin();
    await submitForm();

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Too many failed attempts. Try again after 14:35.");
    expect(alert).toHaveTextContent("4bf92f35");
  });

  it("[UC-004.AC1] shows the EX-WEB-15 session-expired notice when ?expired=1", () => {
    loginMock.mockResolvedValue({ csrfToken: CSRF_VALUE });
    renderLogin("/owner/login?expired=1");

    expect(
      screen.getByText(
        /You were logged out after 8 hours without activity\. Please log in again\./,
      ),
    ).toBeInTheDocument();
  });

  it("[ADR-005] renders inside the shared card shell with a single h1", () => {
    loginMock.mockResolvedValue({ csrfToken: CSRF_VALUE });
    renderLogin();

    const heading = screen.getByRole("heading", { level: 1, name: /owner login/i });
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(screen.getByRole("main").contains(heading)).toBe(true);
  });
});
