import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";

import { fetchSession } from "../lib/auth";

/** True when the `session` cookie currently holds a non-empty value (P-ADR-009). */
function hasSessionCookie(): boolean {
  const session = document.cookie
    .split(";")
    .map((part) => part.trim())
    .find((part) => part.startsWith("session="));
  return session !== undefined && session.slice("session=".length).length > 0;
}

/**
 * The owner-surface auth guard: verifies the session with the BFF, then either
 * renders the children or redirects to the O1 login screen — with `?expired=1`
 * when a session cookie existed but the BFF rejected it (P-ADR-009). The owner
 * surfaces never paint before the session resolves.
 */
export function RequireAuth({ children }: { children: ReactNode }): JSX.Element {
  const navigate = useNavigate();
  const [authenticated, setAuthenticated] = useState(false);

  useEffect(() => {
    let cancelled = false;
    const hadCookie = hasSessionCookie();

    fetchSession()
      .then((session) => {
        if (cancelled) return;
        if (session) {
          setAuthenticated(true);
        } else {
          navigate(hadCookie ? "/owner/login?expired=1" : "/owner/login");
        }
      })
      .catch(() => {
        if (!cancelled) {
          navigate("/owner/login");
        }
      });

    return () => {
      cancelled = true;
    };
  }, [navigate]);

  if (authenticated) {
    return <>{children}</>;
  }

  // A brief, non-revealing hold while the session is verified; the protected
  // content must not appear before the BFF has confirmed the session.
  return (
    <Box component="main" aria-busy="true">
      <Typography component="h1" variant="h4">
        Checking your session…
      </Typography>
    </Box>
  );
}