# How Aux Works

Aux is a single-process Python standard-library HTTP server paired with a strict-CSP vanilla HTML/CSS/JS Progressive Web App (`static/`). No JavaScript build step is required.

## Module map

| Module | Job |
| --- | --- |
| `aux_app/server.py` | Loopback HTTP server, security headers (strict CSP, Permissions-Policy), Range `206` streaming, routing, CSRF checks |
| `aux_app/config.py` | Env-file and environment configuration loader with safe defaults and secret-free `__repr__` |
| `aux_app/onboarding.py` | First-boot `0600` `setup_token.txt` generator and sanitized `StudioProfile` persistence |
| `aux_app/auth.py` | PBKDF2-HMAC-SHA256 PIN verification, single-use challenges, fail-closed first-boot bootstrap, session cookies, rate limits |
| `aux_app/db.py` | WAL-mode SQLite schema, transactions, metadata key-value store |
| `aux_app/clips.py` | Resumable 4 MiB chunked clip uploads, built-in arcade SFX synth, `ffmpeg` render pipeline, optional Diffuser NVENC pass |
| `aux_app/studio.py` | Song Lab, SFX packs, Java/Bedrock music disc packaging, thumbnail generation |
| `aux_app/vault.py` | 10-day retention Vault, pinning, SHA-256 verification, active-transfer reaper guard |
| `aux_app/youtube.py` | Video project planning, checklists, chapters, and continuity memory |
| `aux_app/youtube_publish.py` | OAuth 2.0 `PKCE S256` flow, isolated token storage, fail-closed `allow_public` lock, resumable upload |
| `aux_app/minecraft.py` | Dual Java/Bedrock status, allowlist intents, safe Source RCON spawn rescue, gamechat intake |
| `aux_app/memory_hub.py` | 5-layer persistent memory hub with optional external recall bridge |
| `aux_app/takeout.py` | Safe Vault ZIP takeout export (excludes auth/OAuth secrets) |

## Runtime location

- Default loopback bind: `127.0.0.1:5921` (`AUX_BIND_HOST`, `AUX_BIND_PORT`).
- State directory: `AUX_DB_PATH` (`/var/lib/aux-studio/aux.db`) and `AUX_MEDIA_DIR` (`/var/lib/aux-studio/media`).
- Auth files (`0600`): `AUX_PIN_FILE` (`/etc/aux-studio/pin.json`) and temporary `setup_token.txt` beside it until first PIN creation completes.
- Optional YouTube OAuth config (`0600`): `AUX_YOUTUBE_OAUTH_FILE` (`/etc/aux-studio/youtube_oauth.json`) with tokens isolated at `AUX_YOUTUBE_TOKENS_FILE` (`/var/lib/aux-studio/youtube_tokens.json`).
- Static directory: defaults automatically to `<repo>/static` so fresh clones run immediately.

## Request lifecycle

```mermaid
flowchart LR
    Caller["Browser / API Client"] --> Guard["CSP, Framing & Auth/CSRF Guard"]
    Guard --> Router["aux_app/server.py Dispatch"]
    Router --> Service["Domain Service (Clips / YouTube / Minecraft / Vault)"]
    Service --> Store["SQLite (WAL) & Local Media Dir"]
```

## Health, logs, and verification

- Health probe: `GET http://127.0.0.1:5921/healthz` returns `200` JSON with non-secret booleans.
- Service worker: `GET /sw.js` emits `Cache-Control: no-cache, no-store, must-revalidate` so browsers pick up updates immediately.
- Offline checks: `python3 -m unittest discover -s tests -p "test_*.py" -v` and `node --check static/*.js`.

## Failure modes and guardrails

| Failure mode | System behavior | Operator recovery |
| --- | --- | --- |
| Fresh install, missing `setup_token` | Returns `403 setup_token_required` even on loopback | Read `setup_token.txt` beside `AUX_PIN_FILE` |
| Replay of `bootstrap-pin` after setup | Returns `409 already_initialized` | Sign in with the configured PIN |
| `allow_public` spoofed in onboarding or upload | Ignored / rejected `403` unless disk config enables it | Keep `allow_public: false` unless explicitly desired |
| Optional GPU worker unavailable or busy | Falls back cleanly to local `ffmpeg` | No action needed |
| Unverified channel thumbnail `403` on YouTube | Upload still completes cleanly and reports note | Attach thumbnail in YouTube Studio after verification |
