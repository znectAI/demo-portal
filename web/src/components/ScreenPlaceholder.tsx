import Typography from "@mui/material/Typography";

/**
 * The MUI-styled, accessible placeholder every screen renders until its own
 * story replaces it with real content (screens.md). Always an `<h1>` so each
 * screen has exactly one top-level heading.
 */
export function ScreenPlaceholder(props: { title: string }): JSX.Element {
  return (
    <Typography component="h1" variant="h4">
      {props.title}
    </Typography>
  );
}