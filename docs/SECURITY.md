# Security Policy & Architecture

## Threat Model & Controls

1. **First-Boot Takeover Prevention:** When no `pin.json` exists, `aux_app/onboarding.py` writes a 32-byte random `setup_token.txt` (`0o600`). `POST /api/aux/auth/bootstrap-pin` always requires `setup_token` (compared via `hmac.compare_digest`) by default even on loopback, eliminating proxy header-stripping takeover risks. Tokenless direct loopback setup is disabled unless an operator explicitly sets `AUX_ALLOW_TOKENLESS_LOCAL_SETUP=1`. On success, `pin.json` is written exclusively (`O_CREAT|O_EXCL`, `0o600`) and `setup_token.txt` is deleted.
2. **Session & Auth Hardening:** PINs are hashed with PBKDF2-HMAC-SHA256 (260,000 iterations). Challenge nonces are single-use and rate limited per client IP and globally. Session cookies are `HttpOnly; SameSite=Lax` (plus `Secure` unless `AUX_ALLOW_INSECURE_COOKIE=1` for local dev).
3. **Onboarding Profile Boundary:** `POST /api/aux/onboarding/profile` enforces `X-CSRF-Token`, sanitizes control characters, clamps ports (`1..65535`) and retention (`1..90` days), strictly validates hostnames, and never accepts `allow_public`, OAuth credentials, or filesystem paths.
4. **YouTube Upload Isolation:** OAuth tokens are stored outside SQLite and excluded from Vault ZIP exports. Uploads default to `private`; `public` is blocked unless `allow_public: true` is explicitly configured on disk in `youtube_oauth.json`.
5. **Content Security Policy:** Served with `default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; font-src 'self'; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'self'`.
