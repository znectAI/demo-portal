import { createTheme } from "@mui/material/styles";

/**
 * The single MUI theme every screen renders through (consumers/web-ui).
 *
 * The primary colour is the booking kit's accent (ADR-005) so the owner and
 * privacy screens share the customer screens' palette. MUI's default light
 * palette keeps text on its background at least 4.5:1 apart (WCAG 2.1 AA,
 * NFR-6). Touch targets are raised to screens.md's 44 px minimum, which MUI's
 * default Button is shorter than.
 */
export const theme = createTheme({
  palette: {
    primary: {
      main: "#1d63c9",
    },
  },
  components: {
    MuiButtonBase: {
      styleOverrides: {
        root: {
          minHeight: 44,
        },
      },
    },
  },
});