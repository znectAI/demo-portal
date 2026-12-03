## X5 Configuration and secrets

Cross-cutting: every setting the system needs, and every secret, in one place per environment.

- **One settings object**, typed, loaded once at start-up from the environment; the process
  refuses to start, naming the missing or invalid setting (never its value), when one is wrong.
  Other modules receive the values they need; they don't read the environment themselves.
- **Secrets** (API keys, OAuth client secrets, database password, encryption keys, signing
  secrets) come only from the environment's secret store, are never committed, never logged,
  never in error messages or health responses, and are masked when settings are printed.
- **Data encrypted in the database** (OAuth refresh tokens, TOTP secrets) uses a key from the
  secret store; the key's rotation is a documented operation.
- **Per environment**: local, CI, staging and production differ only in configuration; local and
  CI use fakes for external systems unless a test says otherwise. A `.env.example` lists every
  setting with a safe placeholder.
- **Business settings** the owner changes at runtime (slot length, contact details) are data in
  the database, not configuration.
