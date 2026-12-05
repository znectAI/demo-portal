import { createTheme } from "@mui/material/styles";

/**
 * The single MUI theme every screen renders through (consumers/web-ui).
 *
 * MUI's default light palette already keeps text on its background at least
 * 4.5:1 apart (WCAG 2.1 AA, NFR-6). Touch targets are raised to screens.md's
 * 44 px minimum, which MUI's default Button is shorter than.
 */
export const theme = createTheme({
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