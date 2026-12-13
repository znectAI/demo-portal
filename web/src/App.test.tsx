// Tests for the S-002 app shell (`web/src/App.tsx`, `components/ScreenPlaceholder.tsx`,
// `components/ErrorView.tsx`, `theme.ts`), written against the interfaces in
// docs/plans/issue-32.md.
//
// Covers P-ADR-005 (the React + TypeScript app mounts and renders), consumers/web-ui
// (every screen is an MUI placeholder under `ThemeProvider` + `CssBaseline`),
// EX-WEB-21 (the generic error view renders kind "unexpected", the message and the
// visible 8-character reference, and `AppErrorBoundary` turns a render failure into it),
// screens.md (the nine routes plus the `*` 404), and NFR-6 (a jest-axe scan finds zero
// automatic accessibility violations).
import { render, screen } from "@testing-library/react";
import { axe } from "jest-axe";
import { MemoryRouter } from "react-router-dom";
import { CssBaseline } from "@mui/material";
import { ThemeProvider } from "@mui/material/styles";
import { describe, expect, it, vi } from "vitest";

// App is the default export (main.tsx mounts it as `import App from "./App"`).
import App from "./App";
import { AppErrorBoundary, ErrorView } from "./components/ErrorView";
import { ScreenPlaceholder } from "./components/ScreenPlaceholder";
import { theme } from "./theme";

/** Every route the plan gives a placeholder (owner routes included; auth is S-007). */
const ROUTES = [
  "/",
  "/book/details",
  "/book/review",
  "/book/done",
  "/privacy",
  "/owner/login",
  "/owner",
  "/owner/privacy",
  "/owner/google/callback",
];

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}

function renderWithTheme(path: string) {
  return render(
    <ThemeProvider theme={theme}>
      <CssBaseline />
      <MemoryRouter initialEntries={[path]}>
        <App />
      </MemoryRouter>
    </ThemeProvider>,
  );
}

function Boom(): never {
  throw new Error("boom: a render failure");
}

describe("P-ADR-005", () => {
  it("[P-ADR-005] the app mounts and renders its shell", () => {
    const { container } = renderWithTheme("/");
    expect(container.textContent?.trim()).not.toBe("");
    expect(screen.getByRole("heading", { level: 1 })).toBeInTheDocument();
  });
});

describe("consumers/web-ui", () => {
  it("[consumers/web-ui] renders through the MUI theme provider", () => {
    renderWithTheme("/");
    // The screen is an accessible, MUI-styled <h1> rendered by ScreenPlaceholder.
    expect(screen.getByRole("heading", { level: 1 })).toBeInTheDocument();
  });

  it("[consumers/web-ui] ScreenPlaceholder renders an accessible h1", () => {
    render(<ScreenPlaceholder title="Pick a time" />);
    expect(screen.getByRole("heading", { level: 1, name: "Pick a time" })).toBeInTheDocument();
  });

  it("[consumers/web-ui] theme is an MUI theme", () => {
    // createTheme always produces a palette and typography; this pins that
    // theme.ts exports a real MUI theme used by ThemeProvider.
    expect(theme.palette).toBeDefined();
    expect(theme.typography).toBeDefined();
  });
});

describe("EX-WEB-21", () => {
  it("[EX-WEB-21] ErrorView shows the message and the 8-character reference in an alert", () => {
    render(
      <ErrorView
        error={{
          kind: "unexpected",
          reference: "4bf92f35",
          message: "Something went wrong. Please try again.",
        }}
      />,
    );

    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("Something went wrong. Please try again.");
    expect(alert.querySelector("code")).toHaveTextContent("4bf92f35");
  });

  it("[EX-WEB-21] ErrorView omits the reference when it is empty", () => {
    render(
      <ErrorView
        error={{ kind: "unexpected", reference: "", message: "Something went wrong. Please try again." }}
      />,
    );

    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("Something went wrong. Please try again.");
    expect(alert.querySelector("code")).toBeNull();
  });

  it("[EX-WEB-21] render error shows the generic error view (AppErrorBoundary)", () => {
    const spy = vi.spyOn(console, "error").mockImplementation(() => {});
    try {
      render(
        <AppErrorBoundary>
          <Boom />
        </AppErrorBoundary>,
      );
    } finally {
      spy.mockRestore();
    }

    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("Something went wrong. Please try again.");
    expect(alert.querySelector("code")).toBeNull();
  });
});

describe("screens.md", () => {
  it.each(ROUTES.map((path) => [path]))("[screens.md] route %s renders its placeholder", (path) => {
    renderAt(path);
    const headings = screen.getAllByRole("heading", { level: 1 });
    expect(headings.length).toBeGreaterThan(0);
    expect(headings.some((heading) => (heading.textContent ?? "").trim() !== "")).toBe(true);
  });

  it("[screens.md] unknown path renders the 404 Not found", () => {
    renderAt("/definitely-not-a-route");
    expect(screen.getByText(/Not found/)).toBeInTheDocument();
  });
});

describe("NFR-6", () => {
  it("[NFR-6] app has no automatic accessibility violations", async () => {
    const { container } = renderWithTheme("/");
    const results = await axe(container);
    expect(results).toHaveNoViolations();
  });
});

describe("ADR-005", () => {
  it("[ADR-005] the MUI theme reuses the kit accent colour #1d63c9", () => {
    expect(theme.palette.primary.main).toBe("#1d63c9");
  });
});