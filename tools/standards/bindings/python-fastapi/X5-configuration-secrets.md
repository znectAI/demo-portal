Draft: no reference implementation yet. `app/config.py`: one `pydantic-settings` `Settings`
class (secrets as `SecretStr`), built once in `app/main.py` and passed to what needs it; a
failed validation exits with the setting's name. `.env.example` at the repo root. Encrypted
columns use `cryptography`'s Fernet with the key from the secret store.
