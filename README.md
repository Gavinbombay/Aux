# AUX Studio (Public Edition)

Self-hosted creator studio, CapCut-style video editor, YouTube upload workbench, and Java + Bedrock Minecraft server manager agent with a built-in **First-Boot PIN Setup** and **3-Step Studio Onboarding Wizard**.

## Key Features

- **First-Boot PIN Setup & 3-Step Onboarding Wizard:** On a fresh install with no `pin.json`, AUX generates a `0600` one-time `setup_token.txt` next to `AUX_PIN_FILE`, guides the owner through creating a 4-to-8-digit PIN (always requires `setup_token.txt` by default even on loopback; set `AUX_ALLOW_TOKENLESS_LOCAL_SETUP=1` only for isolated local dev), then launches a 3-step wizard to set Creator Name, YouTube Channel Name, Parent / Admin Label, Minecraft World & Ports, Spawn Coords, and Vault Retention Window. Reopen anytime via the top-bar **Setup** button.
- **Top-Level CapCut-Style Video Editor (`Video Editor` / `Videos`):** Drag-and-drop gameplay upload (MP4, MOV, WebM up to 256 MB), playback transport bar, **Split** at playhead with Undo, 3-lane color-coded visual timeline (`Video`, `Audio`, `FX`), instant slow-mo replay (`0.5x`), `1.35x` zoom punch, live mic voice-overs with Voice FX, webcam PiP / `9:16` Shorts Split, 6-pad arcade SFX soundboard, Canvas-2D pop captions, and Vault music auto-ducking.
- **Phone & Desktop YouTube Upload Drawer:** Always reachable on every video project card (2-column desktop, 1-column thumb-friendly mobile with `16px` inputs), live `16:9` cover preview, 4-chip readiness row, live title/description counters, non-clobbering chapters sync, `Download MP4`, `Copy Title & Desc`, and optional OAuth 2.0 `PKCE S256` resumable upload where **Public** stays locked unless `allow_public: true` is set on disk in `youtube_oauth.json`.
- **Song Lab & 10-Day Auto-Clean Vault:** Prompt-driven songs, sound effects, Java/Bedrock music discs, pinned favorites, and safe ZIP takeout exports.
- **Minecraft Server Manager & 5-Layer Memory Hub:** Dual Java + Bedrock server status, allowlist management, safe spawn rescue via Source RCON, gamechat intake, and persistent layered memory.

## Quick Start

```bash
cp .env.example .env
export AUX_ENV_FILE="$(pwd)/.env"
python3 -m aux_app.server
```

Open `http://127.0.0.1:5921` and enter the one-time token from `setup_token.txt` (next to `AUX_PIN_FILE`) to create your PIN and finish the 3-step onboarding wizard.

## Testing

```bash
python3 -m unittest discover -s tests -p "test_*.py"
```

## Security & Privacy

See [docs/SECURITY.md](docs/SECURITY.md) and [AUDIT.md](AUDIT.md). All YouTube uploads default strictly to `private` and require explicit server-side configuration to enable `public`. This public edition contains zero personal data, zero live credentials, and zero hardcoded LAN addresses.
