# Design Notes

- **Theme:** Dark voxel-inspired creator studio palette (`#100C20`, `#A883FF`, `#73E7D3`, `#FFD39A`) with high-contrast text and generous `44px-54px` touch targets.
- **Distinct Desktop vs Mobile Ergonomics:** Desktop (`>=960px`) provides a single-row 6-tab header, sticky video preview stage, 3-column tool rail, and 2-column YouTube upload drawer. Mobile (`<=959px`) uses a fixed 6-tab bottom bar (`Ask | Songs | Videos | Vault | YouTube | World`), horizontal CapCut icon tool rail, single-column `16px` form fields (no iOS zoom), and zero horizontal overflow down to `320px`.
- **Zero-Config Onboarding:** All creator identity, channel branding, Minecraft host/ports, spawn coordinates, and retention window live in SQLite `meta` via `aux_app/onboarding.py` so one public image adapts cleanly to any family or creator studio.
- **Safety-First Defaults:** Pure DOM (`textContent`) rendering for user-supplied strings, strict CSP (`script-src 'self'`), CSRF tokens on state-changing routes, and fail-closed `allow_public: false` YouTube privacy enforcement.
