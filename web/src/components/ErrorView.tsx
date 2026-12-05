import { Component } from "react";
import type { ReactNode } from "react";
import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";

/** The generic "unexpected" problem the user can quote (EX-WEB-21). */
export type UnexpectedError = {
  kind: "unexpected";
  reference: string;
  message: string;
};

const DEFAULT_MESSAGE = "Something went wrong. Please try again.";

/**
 * EX-WEB-21's web-half deliverable: the message in an `role="alert"` region
 * and, when present, the 8-character `reference` in a `<code>` so the customer
 * can quote it (P-ADR-007, NFR-10).
 */
export function ErrorView(props: { error: UnexpectedError }): JSX.Element {
  const { error } = props;
  return (
    <Box role="alert">
      <Typography component="p">{error.message}</Typography>
      {error.reference === "" ? null : (
        <Typography component="code">{error.reference}</Typography>
      )}
    </Box>
  );
}

type BoundaryProps = { children: ReactNode };
type BoundaryState = { error: UnexpectedError | null };

/**
 * Turns any render failure into the generic unexpected-error view. `getDerivedStateFromError`
 * alone makes this an error boundary; the thrown error is deliberately not shown to the user
 * (P-ADR-006: unexpected errors reveal no internals).
 */
export class AppErrorBoundary extends Component<BoundaryProps, BoundaryState> {
  state: BoundaryState = { error: null };

  static getDerivedStateFromError(): BoundaryState {
    return { error: { kind: "unexpected", reference: "", message: DEFAULT_MESSAGE } };
  }

  render(): ReactNode {
    if (this.state.error) {
      return <ErrorView error={this.state.error} />;
    }
    return this.props.children;
  }
}