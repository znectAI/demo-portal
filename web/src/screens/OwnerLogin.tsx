import { useState } from "react";
import type { FormEvent } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";

import { login } from "../lib/auth";

/** EX-WEB-15: shown when the session cookie lapsed after 8 idle hours. */
const SESSION_EXPIRED_NOTICE =
  "You were logged out after 8 hours without activity. Please log in again.";

/** A login failure in display terms — the shape `LoginError` and the mock both carry. */
type LoginFailure = { kind: string; message: string; reference?: string };

/** The O1 login screen: email + password + authenticator code (EX-WEB-13/14/15). */
export function OwnerLogin(): JSX.Element {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const expired = searchParams.get("expired") === "1";

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [failure, setFailure] = useState<LoginFailure | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFailure(null);
    setSubmitting(true);
    try {
      await login(email, password, code);
      navigate("/owner");
    } catch (err) {
      // The rejection may be a `LoginError` or a same-shaped object (the test mock),
      // so discriminate on the documented fields rather than `instanceof`.
      const candidate = err as Partial<LoginFailure> | null;
      if (candidate && typeof candidate.kind === "string" && typeof candidate.message === "string") {
        setFailure({
          kind: candidate.kind,
          message: candidate.message,
          reference: candidate.reference,
        });
      } else {
        setFailure({ kind: "unexpected", message: "Something went wrong. Please try again." });
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Box component="main">
      <Typography component="h1" variant="h4">
        Owner login
      </Typography>

      {expired ? <Typography component="p">{SESSION_EXPIRED_NOTICE}</Typography> : null}

      <Box component="form" onSubmit={handleSubmit} noValidate>
        <Box>
          <TextField
            id="owner-email"
            label="Email"
            type="email"
            autoComplete="email"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            required
          />
        </Box>
        <Box>
          <TextField
            id="owner-password"
            label="Password"
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            required
          />
        </Box>
        <Box>
          <TextField
            id="owner-code"
            label="Authenticator code"
            inputMode="numeric"
            autoComplete="one-time-code"
            value={code}
            onChange={(event) => setCode(event.target.value)}
            required
          />
        </Box>

        {failure ? (
          <Box role="alert">
            <Typography component="p">{failure.message}</Typography>
            {failure.reference ? (
              <Typography component="code">{failure.reference}</Typography>
            ) : null}
          </Box>
        ) : null}

        <Button type="submit" variant="contained" disabled={submitting}>
          Log in
        </Button>
      </Box>
    </Box>
  );
}