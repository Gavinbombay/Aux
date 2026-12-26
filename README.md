<p align="center"><img src="docs/assets/aux-mark.png" alt="Aux mark" width="88"></p>

# Aux

### Your studio. Songs, video, and worlds.

[![License: Apache License 2.0](docs/badges/license.svg)](LICENSE)
[![Tests: 172 Python + 7 JS passed](docs/badges/build.svg)](#quickstart)
[![Security audit: PASS, zero open findings](docs/badges/security-audit.svg)](AUDIT.md)

![Aux glowing voxel world cube linked to electric purple audio waveforms and amber film timeline rails](docs/assets/aux-hero.jpg)

**Aux is a self-hosted creator studio, CapCut-style video editor, YouTube upload workbench, and Java + Bedrock Minecraft server manager agent built for creators and families.** It ships with zero hardcoded personal data, a fail-closed first-boot PIN setup, and a 3-step interactive onboarding wizard so any self-hoster can deploy it cleanly in minutes.

[For AI agents](#for-ai-agents) · [How it works](HOW-IT-WORKS.md) · [Architecture](#architecture) · [Quickstart](#quickstart) · [Captures](docs/CAPTURES.md) · [Security notes](docs/SECURITY.md) · [Security audit](AUDIT.md)

## Features

- **Fail-closed first-boot onboarding**: Generates a `0600` one-time `setup_token.txt` (`O_CREAT|O_EXCL`) when no PIN exists; setup always requires the token by default even on loopback, creates a PBKDF2-hashed `0600` `pin.json`, deletes the token, and launches a 3-step wizard (`Creator`, `Minecraft`, `Ready`).
- **Top-level CapCut-style video editor**: Dedicated `Video Editor` desktop tab and `Videos` mobile tab with drag-and-drop gameplay uploads (MP4, MOV, WebM up to 256 MB), playback transport bar, one-tap **Split** at playhead with Undo, 3-lane color-coded visual timeline (`Video`, `Audio`, `FX`), `0.5x` instant slow-mo replay, `1.35x` zoom punch, live mic voice-overs with Voice FX, webcam PiP / `9:16` Shorts Split, 6-pad arcade SFX soundboard, Canvas-2D pop captions, and Vault music auto-ducking.
- **Phone and desktop YouTube upload drawer**: Always reachable on every video project card (2-column desktop, 1-column mobile with `16px` inputs), live `16:9` cover preview, 4-chip readiness row, live title/description counters, non-clobbering chapter sync, `Download MP4`, `Copy Title & Desc`, and optional OAuth 2.0 `PKCE S256` resumable upload with **Public** locked unless `allow_public: true` is set on disk.
- **Song Lab and 10-day auto-clean Vault**: Prompt-driven songs, sound effects, Java/Bedrock music discs, pinned favorites, SHA-256 verified ZIP takeout exports, and automatic expiry cleanup guarded against active transfers.
- **Java + Bedrock Minecraft server manager**: Dual-edition server status, allowlist management, safe spawn rescue over Source RCON, gamechat intake, coordinate journal, and 5-layer persistent memory.
- **Distinct phone and desktop ergonomics**: Desktop (`>=960px`) serves a single-row 6-tab bar and sticky preview stage; mobile (`<=959px`) serves a fixed 6-tab bottom bar, horizontal icon tool rail, and zero horizontal overflow down to `320px`.
- **Optional GPU worker offload**: Dispatches final MP4 transcode passes to an idle Diffuser NVENC lane (`gpu-nvenc-01`) only when active, small enough for the RPC cap, and within thermal headroom, falling back cleanly to local `ffmpeg`.

## For AI agents

- Bind strictly to `127.0.0.1` loopback behind a TLS reverse proxy in production.
- Never call state-changing `/api/aux/*` endpoints without a valid session cookie plus `X-CSRF-Token` (or `X-Aux-Session` header for CLI/test clients).
- Keep `allow_public: false` inside `youtube_oauth.json` unless the channel owner explicitly enables public publishing on disk.
- Read `/healthz` or `/api/aux/onboarding/profile` for non-secret readiness booleans (`ffmpeg_ready`, `memory_ready`, `youtube_configured`).

| Endpoint | Method | Auth | Purpose |
| --- | --- | --- | --- |
| `/healthz` | `GET` | Public | Non-secret service and brain readiness telemetry |
| `/api/aux/auth/challenge` | `GET` | Public | Single-use nonce, CSRF token, and `setup_required` flag |
| `/api/aux/auth/bootstrap-pin` | `POST` | One-time `setup_token.txt` | Exclusive first-boot PIN creation (`0600`, `409` on replay) |
| `/api/aux/auth/unlock` | `POST` | Challenge + PIN | PBKDF2 PIN verification and session issuance |
| `/api/aux/onboarding/profile` | `GET`/`POST` | Session + CSRF | Read or save sanitized creator, channel, and Minecraft profile |
| `/api/aux/clips/*` | `GET`/`POST` | Session + CSRF | Chunked video uploads, starter recipes, SFX, and `ffmpeg` renders |
| `/api/aux/youtube/*` | `GET`/`POST` | Session + CSRF | Video projects, chapters, OAuth PKCE flow, and resumable upload |
| `/api/aux/world/*` | `GET`/`POST` | Session + CSRF | Minecraft status, allowlist intents, spawn rescue, and coordinates |

## Architecture

```mermaid
flowchart LR
    Browser["Browser (Desktop / Phone)"] --> Edge["Loopback HTTP / TLS Proxy"]
    Edge --> Server["aux_app/server.py (Strict CSP + CSRF)"]
    Server --> Auth["Onboarding & PIN Auth (PBKDF2)"]
    Server --> Clips["Video Editor (ffmpeg / Optional NVENC)"]
    Server --> YT["YouTube Studio (OAuth PKCE)"]
    Server --> MC["Minecraft Manager (Source RCON)"]
    Server --> Store["SQLite + 10-Day Vault + Memory Hub"]
```

## Quickstart

Requires **Python 3.11+** (`ffmpeg` recommended for video rendering and audio packaging).

```bash
git clone https://github.com/Gavinbombay/Aux.git
cd Aux
cp docs/runtime.env.example .env
export AUX_ENV_FILE="$(pwd)/.env"
python3 -m aux_app.server
```

1. Open `http://127.0.0.1:5921` in your browser.
2. Enter the one-time setup token from `setup_token.txt` (created mode `0600` beside `AUX_PIN_FILE`) and choose your 4-to-8-digit Studio PIN.
3. Complete the **3-step Studio Onboarding Wizard** (`1. Creator`, `2. Minecraft`, `3. Ready`) to personalize your channel name, Minecraft server host/ports, spawn coordinates, and Vault retention window.

### Run the offline test suite

```bash
python3 -m unittest discover -s tests -p "test_*.py" -v
```

### Verify JavaScript syntax

```bash
for f in static/*.js; do node --check "$f"; done
```

## Screenshots

| 3-Step Onboarding Wizard | CapCut-Style Video Editor | YouTube Upload Drawer |
| --- | --- | --- |
| ![3-step onboarding wizard](docs/captures/onboarding-wizard.png) | ![CapCut-style video editor](docs/captures/video-editor.png) | ![YouTube upload drawer](docs/captures/youtube-upload-drawer.png) |

See [docs/CAPTURES.md](docs/CAPTURES.md) for capture details and reproduction notes.

## Video Editor & YouTube Uploads

The **Video Editor** lives right in the main navigation bar (`Video Editor` on desktop, `Videos` on mobile). Drop clips straight into the stage to preview locally before upload, split clips at the playhead with full Undo history, layer voice-over + webcam PiP + arcade SFX + pop captions + Vault music, and export directly into a YouTube project card.

Every YouTube project card opens a responsive upload drawer with live `16:9` cover preview, readiness chips, privacy pills (`Private` default, `Public` locked until enabled on disk), `Download MP4`, and `Copy Title & Desc` for manual phone posting even before OAuth setup is configured.

## Security & License

- **Security Policy**: [docs/SECURITY.md](docs/SECURITY.md)
- **Independent Audit**: [AUDIT.md](AUDIT.md)
- **Architecture Notes**: [DESIGN.md](DESIGN.md)
- **Operator Guide**: [HOW-IT-WORKS.md](HOW-IT-WORKS.md)
- **License**: [Apache License 2.0](LICENSE) (see [NOTICE](NOTICE) for font attributions)
