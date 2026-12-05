import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";

import { fetchSession } from "../lib/auth";

/**
 * The owner-surface auth guard: verifies the session with the BFF, then either
 * renders the children or redirects to the O1 login screen — with `?expired=1`
 * when the BFF rejected a session cookie it was sent (EX-WEB-15). The session
 * cookie is HttpOnly, so the decision comes from the BFF's 401 reason, not from
 * `document.cookie`. The owner surfaces never paint before the session resolves.
 */
export function RequireAuth({ children }: { children: ReactNode }): JSX.Element {
  const navigate = useNavigate();
  const [authenticated, setAuthenticated] = useState(false);

  useEffect(() => {
    let cancelled = false;

    fetchSession()
      .then((result) => {
        if (cancelled) return;
        if (result.kind === "authenticated") {
          setAuthenticated(true);
        } else {
          navigate(result.kind === "expired" ? "/owner/login?expired=1" : "/owner/login");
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