# Audit Status

## Latest Security Audit (`v1.0.0`)

- **Verdict:** **`CLEAN_PASS`** (`0` Critical / `0` High / `0` Medium / `0` Low / `0` open Info / `0` `needs_validation`)
- **Audited Runtime Commit:** `7b850e9` (`main`)
- **Audit Tooling:** Source-first defensive security audit (`gpt-6-luna`, `reasoning effort: high`)
- **Audit Sessions:**
  - Onboarding & sanitization full audit (`4c2b852`): **`CLEAN_PASS`** (`0/0/0/0/0/0`, session `01a2b2ed-9c66-7511-900a-30e00548c510`)
  - Public release runtime delta (`4c2b852..7b850e9`): `0` C / `0` H / `0` M / `0` L / `0` `needs_validation` (session `01a2b352-a41d-7b60-9d05-a00709ce54a9`; sole `info` item `nuc_ffmpeg` renamed to `local_ffmpeg` in `7b850e9`)
- **Verified Controls:**
  - Fail-closed first-boot PIN setup: `0600` `setup_token.txt` (`O_CREAT|O_EXCL`) always required by default even on loopback unless `AUX_ALLOW_TOKENLESS_LOCAL_SETUP=1`; atomic single-use challenge claim; exclusive `0600` `pin.json`; `setup_token.txt` unlinked after bootstrap; `409 already_initialized` on replay.
  - CSRF validation on `POST /api/aux/onboarding/profile` and all state-changing cookie-authenticated routes; strict hostname/port/retention sanitization; `allow_public` ignored outside disk config.
  - Strict CSP (`default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; font-src 'self'; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'self'`).
  - Portable `static_dir` default contained by canonical-root traversal guard; strict `ALLOWED_SSH_HOSTS` allowlist (`gpu-worker-01`, `gpu-worker-02`).
  - YouTube OAuth `PKCE S256`, isolated token file excluded from SQLite and ZIP takeout, fail-closed `allow_public: false` privacy lock.
  - Clean `git archive HEAD` snapshot scan: `0` personal/homelab identifiers, `0` em/en dashes, `0` PNG metadata text chunks (`tEXt`/`iTXt`/`zTXt`/`eXIf`).
- **Automated Verification:**
  - `172/172` Python offline unit tests (`unittest`)
  - `7/7` JavaScript syntax checks (`node --check`)
  - Ephemeral localhost Playwright E2E (`1440x900`, `390x844`) for first-boot PIN setup, 3-step onboarding wizard, CapCut-style video editor, and YouTube upload drawer
