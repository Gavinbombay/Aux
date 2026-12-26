# Audit Status

- **Security Model:** Source-first defensive audit covers PIN PBKDF2-HMAC-SHA256 verification, atomic single-use challenge claiming, first-boot local-vs-proxied `setup_token.txt` enforcement (`O_CREAT|O_EXCL`, `0o600`), CSRF validation on onboarding and mutation routes, strict CSP, `HttpOnly; SameSite=Lax` session cookies, loopback-only forwarding-header trust, and fail-closed YouTube `allow_public` locking.
- **Public-Safe Verification:** Automated zero-personal-data scan, secret/hygiene scan, full Python unittest suite, JS syntax verification, ephemeral onboarding Playwright E2E, and read-only `gpt-6-luna --effort high` security review run prior to any public release.
