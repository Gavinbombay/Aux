/* AUX v2.0 MyCraft Server Controls + 5-Layer Memory Brain */
(() => {
  "use strict";

  const App = window.AuxApp;
  if (!App) return;

  const LAYERS = [
    { id: "creator_profile", label: "About Me", starter: "My favorite color is purple and I love building cool bases!" },
    { id: "music_taste", label: "Music Vibe", starter: "I love upbeat chiptune boss music and arcade synthwave." },
    { id: "youtube_channel", label: "YouTube", starter: "My videos are fun Minecraft challenges with custom music." },
    { id: "mycraft_world", label: "MyCraft World", starter: "Remember to check my main survival base near spawn." },
    { id: "ideas_and_goals", label: "Ideas & Goals", starter: "Goal: upload a Warden survival video with my own boss song!" },
  ];

  const STYLE_TRIM_PIECES = [
    { id: "diamond_chestplate", label: "Diamond Chestplate" },
    { id: "netherite_chestplate", label: "Netherite Chestplate" },
    { id: "diamond_helmet", label: "Diamond Helmet" },
    { id: "netherite_helmet", label: "Netherite Helmet" },
  ];

  const STYLE_TRIM_PATTERNS = [
    { id: "silence", label: "Silence (Deep Dark)" },
    { id: "ward", label: "Ward (Ancient City)" },
    { id: "spire", label: "Spire (End City)" },
    { id: "rib", label: "Rib (Nether Fortress)" },
    { id: "eye", label: "Eye (Stronghold)" },
    { id: "tide", label: "Tide (Ocean Monument)" },
    { id: "vex", label: "Vex (Woodland Mansion)" },
    { id: "sentry", label: "Sentry (Outpost)" },
  ];

  const STYLE_TRIM_MATERIALS = [
    { id: "amethyst", label: "Amethyst Shard" },
    { id: "diamond", label: "Diamond" },
    { id: "emerald", label: "Emerald" },
    { id: "gold", label: "Gold Ingot" },
    { id: "redstone", label: "Redstone Dust" },
    { id: "lapis", label: "Lapis Lazuli" },
    { id: "netherite", label: "Netherite Ingot" },
    { id: "quartz", label: "Nether Quartz" },
  ];

  const STYLE_BANNER_COLORS = [
    { id: "purple", label: "Purple" },
    { id: "black", label: "Black" },
    { id: "cyan", label: "Cyan" },
    { id: "magenta", label: "Magenta" },
    { id: "blue", label: "Blue" },
    { id: "white", label: "White" },
    { id: "yellow", label: "Yellow" },
    { id: "pink", label: "Pink" },
  ];

  const STYLE_BANNER_PATTERNS = [
    { id: "skull", label: "Skull Charge" },
    { id: "flower", label: "Flower Charge" },
    { id: "creeper", label: "Creeper Charge" },
    { id: "rhombus", label: "Diamond Lozenge" },
    { id: "border", label: "Border" },
    { id: "gradient", label: "Top Gradient" },
    { id: "triangles_bottom", label: "Bottom Spikes" },
  ];

  const SIGN_COLORS = [
    { code: "d", label: "Light Purple", cls: "swatch-d" },
    { code: "5", label: "Dark Purple", cls: "swatch-5" },
    { code: "b", label: "Aqua Teal", cls: "swatch-b" },
    { code: "3", label: "Dark Aqua", cls: "swatch-3" },
    { code: "6", label: "Gold", cls: "swatch-6" },
    { code: "e", label: "Yellow", cls: "swatch-e" },
    { code: "a", label: "Bright Green", cls: "swatch-a" },
    { code: "c", label: "Coral Red", cls: "swatch-c" },
    { code: "l", label: "Bold Text", cls: "swatch-l" },
    { code: "r", label: "Reset Style", cls: "swatch-r" },
  ];

  const worldState = {
    edition: "bedrock",
    questMode: "build",
    activeLayer: "all",
    styleTab: "trim",
    trimPiece: "diamond_chestplate",
    trimPattern: "silence",
    trimMaterial: "amethyst",
    bannerBase: "purple",
    bannerPattern: "skull",
    bannerColor: "cyan",
    pendingFriendIntent: null,
    pendingRescueIntent: null,
    pendingTicketIntent: null,
    lastQuestIdea: null,
    memoryItems: [],
    layerMeta: [],
    coordEntries: [],
    archivedCoords: [],
    archivedCount: 0,
    archivedOpen: false,
    archiveArmedId: "",
    restoreArmedId: "",
    archiveArmTimer: 0,
    coordDimFilter: "all",
    coordTagFilter: "all",
    coordSearchQuery: "",
    coordDistFrom: "",
    coordDistTo: "",
    coordShowHistory: false,
    coordFormOpen: false,
    coordDistOpen: false,
    activeWorldSection: "coords",
    coordEditing: null,
    coordConflict: null,
    nextNote: "",
    nextNoteUpdatedAt: null,
    nextNoteDirty: false,
    nextNoteBusy: false,
  };

  /* ========================
     MYCRAFT SERVER STATUS
     ======================== */
  async function loadWorlds() {
    const res = await App.api("/api/aux/worlds");
    if (!res.ok || !res.data) return;
    App.state.worlds = res.data;

    const srv = res.data.server || {};
    const dot = document.getElementById("serverDot");
    const nameEl = document.getElementById("serverName");
    const statusEl = document.getElementById("serverStatusText");
    const badgeEl = document.getElementById("serverPlayersBadge");
    const hostEl = document.getElementById("serverHostCode");
    const portsEl = document.getElementById("serverPortsCode");
    const playersWrap = document.getElementById("onlinePlayersWrap");
    const rescueChips = document.getElementById("rescueQuickChips");
    const studioNote = document.getElementById("studioHostNote");

    const online = Boolean(srv.online);
    if (dot) dot.className = "live-dot " + (online ? "dot-online" : "dot-offline");
    if (nameEl) nameEl.textContent = srv.name || "MyCraft Server";
    if (statusEl) {
      statusEl.textContent = srv.status_text || (online ? "Server is online and ready to play!" : "Server is resting right now.");
    }
    const pOnline = Number(srv.players_online || 0);
    const pMax = Number(srv.players_max || 20);
    if (badgeEl) {
      badgeEl.textContent = pOnline + " / " + pMax + " playing";
      badgeEl.className = "status-pill " + (online ? "status-teal" : "status-amber");
    }
    if (hostEl) hostEl.textContent = srv.host || "play.example.test";
    if (portsEl) {
      const jp = srv.java_port || 25565;
      const bp = srv.bedrock_port || 19132;
      portsEl.textContent = "Java " + jp + " | Bedrock " + bp;
    }

    const players = Array.isArray(srv.players) ? srv.players : [];
    if (playersWrap) {
      if (players.length) {
        playersWrap.innerHTML =
          '<span class="helper-note">Playing right now:</span>' +
          players.map((p) => '<span class="status-pill status-teal">' + App.esc(p) + "</span>").join("");
      } else {
        playersWrap.innerHTML = '<span class="helper-note">' + (online ? "No players online yet. Hop in!" : "Players will show up here when MyCraft is online.") + "</span>";
      }
    }

    if (rescueChips) {
      rescueChips.innerHTML = players.map((p) =>
        '<button type="button" class="chip-btn" data-rescue-pick="' + App.esc(p) + '">Rescue ' + App.esc(p) + "</button>"
      ).join("");
    }

    if (studioNote && res.data.studio_hosts) {
      const sh = res.data.studio_hosts;
      const summary = sh.summary || (sh.powerd_online ? "Studio computer ready (auto-wakes when needed)" : "");
      studioNote.textContent = summary;
    }
  }

  /* ========================
     FRIENDS WHITELIST (2-STEP)
     ======================== */
  function selectEdition(ed) {
    worldState.edition = ed === "java" ? "java" : "bedrock";
    document.querySelectorAll(".edition-pill").forEach((pill) => {
      const active = pill.getAttribute("data-edition") === worldState.edition;
      pill.classList.toggle("is-selected", active);
      pill.setAttribute("aria-checked", active ? "true" : "false");
    });
  }

  async function loadFriends() {
    const res = await App.api("/api/aux/friends");
    if (!res.ok || !res.data) return;
    const items = Array.isArray(res.data.items) ? res.data.items : [];
    const badge = document.getElementById("friendsCountBadge");
    if (badge) badge.textContent = items.length + (items.length === 1 ? " friend" : " friends");

    const list = document.getElementById("friendsList");
    if (!list) return;
    if (!items.length) {
      list.innerHTML = '<p class="helper-note">No friends added yet. Type a Minecraft name above to invite a friend!</p>';
      return;
    }

    list.innerHTML = items.map((f) => {
      const gName = f.game_name || f.name || "Friend";
      const ed = String(f.edition || "bedrock").toLowerCase();
      return (
        '<div class="list-row">' +
        '<div><strong>' + App.esc(gName) + '</strong> <span class="status-pill status-purple">' + App.esc(ed === "java" ? "Java" : "Bedrock") + "</span></div>" +
        '<button type="button" class="btn btn-danger btn-sm" data-friend-remove="' + App.esc(gName) + '" data-friend-edition="' + App.esc(ed) + '">Remove</button>' +
        "</div>"
      );
    }).join("");
  }

  function renderFriendConfirm() {
    const box = document.getElementById("friendConfirmBox");
    if (!box) return;
    const intent = worldState.pendingFriendIntent;
    if (!intent) {
      box.classList.add("hidden");
      box.innerHTML = "";
      return;
    }
    box.classList.remove("hidden");
    box.innerHTML =
      '<p class="muted-copy"><strong>Double-check:</strong> ' + App.esc(intent.summary || ("Update friend " + intent.game_name + "?")) + "</p>" +
      '<div class="form-actions-row">' +
      '<button type="button" id="confirmFriendBtn" class="btn btn-teal btn-sm">Yes, Do It!</button>' +
      '<button type="button" id="cancelFriendBtn" class="btn btn-ghost btn-sm">Cancel</button>' +
      "</div>";
  }

  async function startFriendIntent(operation, edition, gameName) {
    const clean = String(gameName || "").trim();
    if (!clean) {
      App.toast("Type your friend's Minecraft name first!", "warn");
      return;
    }
    const res = await App.api("/api/aux/friends/intents", {
      method: "POST",
      body: { operation, edition, game_name: clean },
    });
    if (res.ok && res.data && res.data.intent_id) {
      worldState.pendingFriendIntent = res.data;
      renderFriendConfirm();
    } else {
      const errMsg = (res.data && (res.data.message || res.data.error)) || "Check that username and try again (letters, numbers, spaces or underscores).";
      App.toast(errMsg, "error");
    }
  }

  async function confirmFriendIntent() {
    const intent = worldState.pendingFriendIntent;
    if (!intent) return;
    const res = await App.api("/api/aux/friends/confirm", {
      method: "POST",
      body: {
        intent_id: intent.intent_id,
        confirmation_token: intent.confirmation_token,
      },
    });
    worldState.pendingFriendIntent = null;
    renderFriendConfirm();
    if (res.ok) {
      const inp = document.getElementById("friendNameInput");
      if (inp) inp.value = "";
      App.toast((res.data && res.data.message) || "Friends list updated!", "success");
      loadFriends();
    } else {
      App.toast((res.data && res.data.message) || "Could not finish that friend update.", "error");
    }
  }

  /* ========================
     STUCK-PLAYER RESCUE (2-STEP)
     ======================== */
  function renderRescueConfirm() {
    const box = document.getElementById("rescueConfirmBox");
    if (!box) return;
    const intent = worldState.pendingRescueIntent;
    if (!intent) {
      box.classList.add("hidden");
      box.innerHTML = "";
      return;
    }
    box.classList.remove("hidden");
    box.innerHTML =
      '<p class="muted-copy"><strong>Confirm Rescue:</strong> ' + App.esc(intent.summary || ("Send " + intent.game_name + " to Spawn?")) + "</p>" +
      '<div class="form-actions-row">' +
      '<button type="button" id="confirmRescueBtn" class="btn btn-teal btn-sm">Yes, Rescue to Spawn!</button>' +
      '<button type="button" id="cancelRescueBtn" class="btn btn-ghost btn-sm">Cancel</button>' +
      "</div>";
  }

  async function startRescueIntent(gameName) {
    const clean = String(gameName || "").trim();
    if (!clean) {
      App.toast("Type a player name to rescue!", "warn");
      return;
    }
    const res = await App.api("/api/aux/rescue/intents", {
      method: "POST",
      body: { game_name: clean },
    });
    if (res.ok && res.data && res.data.intent_id) {
      worldState.pendingRescueIntent = res.data;
      renderRescueConfirm();
    } else {
      App.toast((res.data && res.data.message) || "Check that player name and try again.", "error");
    }
  }

  async function confirmRescueIntent() {
    const intent = worldState.pendingRescueIntent;
    if (!intent) return;
    const res = await App.api("/api/aux/rescue/confirm", {
      method: "POST",
      body: {
        intent_id: intent.intent_id,
        confirmation_token: intent.confirmation_token,
      },
    });
    worldState.pendingRescueIntent = null;
    renderRescueConfirm();
    if (res.ok && res.data) {
      App.toast(res.data.message || "Rescue signal sent!", res.data.rescued ? "success" : "info");
    } else {
      App.toast((res.data && res.data.message) || "Could not send rescue right now.", "warn");
    }
  }

  /* ========================
     BUILD & QUEST IDEA GENERATOR
     ======================== */
  function selectQuestMode(mode) {
    worldState.questMode = ["build", "quest", "challenge"].indexOf(mode) !== -1 ? mode : "build";
    document.querySelectorAll("#questModePills .quest-pill").forEach((pill) => {
      const active = pill.getAttribute("data-qmode") === worldState.questMode;
      pill.classList.toggle("is-selected", active);
      pill.setAttribute("aria-checked", active ? "true" : "false");
    });
  }

  async function rollQuestIdea(themeOverride) {
    const themeInput = document.getElementById("questThemeInput");
    const theme = typeof themeOverride === "string"
      ? themeOverride
      : String((themeInput && themeInput.value) || "").trim();
    if (themeInput && typeof themeOverride === "string") {
      themeInput.value = themeOverride;
    }

    const btn = document.getElementById("rollQuestBtn");
    if (btn) {
      btn.disabled = true;
      btn.textContent = "Rolling...";
    }

    const res = await App.api("/api/aux/mycraft/quest-idea", {
      method: "POST",
      body: { theme, mode: worldState.questMode },
    });

    if (btn) {
      btn.disabled = false;
      btn.textContent = "Roll Idea!";
    }

    if (res.ok && res.data && res.data.idea) {
      const idea = res.data.idea;
      worldState.lastQuestIdea = idea;
      const box = document.getElementById("questResultCard");
      if (!box) return;
      box.classList.remove("hidden");
      const steps = Array.isArray(idea.steps) ? idea.steps : [];
      box.innerHTML =
        '<div class="card-head-row">' +
        '<h4 class="card-title">' + App.esc(idea.title || "Awesome MyCraft Idea") + "</h4>" +
        '<span class="status-pill status-purple">' + App.esc(idea.type || worldState.questMode) + "</span>" +
        "</div>" +
        '<p class="muted-copy">' + App.esc(idea.summary || "") + "</p>" +
        (steps.length
          ? '<ol class="welcome-list">' + steps.map((s) => "<li>" + App.esc(s) + "</li>").join("") + "</ol>"
          : "") +
        (idea.bonus_challenge
          ? '<p class="hook-quote"><strong>Bonus Challenge:</strong> ' + App.esc(idea.bonus_challenge) + "</p>"
          : "") +
        '<div class="form-actions-row">' +
        '<button type="button" id="questToSongBtn" class="btn btn-teal btn-sm">Make a Song for This Quest</button>' +
        "</div>";
    } else {
      App.toast("Could not roll a quest idea right now. Try again!", "warn");
    }
  }

  /* ========================
     R11-A: MYCRAFT WORLD JOURNAL & BASE COORDS TIMELINE
     ======================== */
  const COORD_DIM_META = {
    overworld: { label: "Overworld", cls: "status-teal" },
    nether: { label: "Nether", cls: "status-amber" },
    end: { label: "The End", cls: "status-purple" },
  };

  function computePortalTwin(dim, x, z) {
    if (!Number.isInteger(x) || !Number.isInteger(z)) return null;
    if (dim === "overworld") {
      return { dimension: "nether", x: Math.floor(x / 8), z: Math.floor(z / 8) };
    }
    if (dim === "nether") {
      return { dimension: "overworld", x: x * 8, z: z * 8 };
    }
    return null;
  }

  function formatPortalTwinText(twin) {
    if (!twin || !twin.dimension) return "";
    const dimName = twin.dimension === "nether" ? "Nether" : "Overworld";
    return dimName + " Portal Twin: X " + twin.x + ", Z " + twin.z;
  }

  function formatTpCommand(entry) {
    if (!entry) return "";
    const x = Math.trunc(Number(entry.x) || 0);
    const y = Math.trunc(Number(entry.y) || 0);
    const z = Math.trunc(Number(entry.z) || 0);
    return "/tp @s " + x + " " + y + " " + z;
  }

  function scrubSpotExportField(raw, maxLen) {
    const s = String(raw == null ? "" : raw)
      .replace(/[\u0000-\u001f\u007f]+/g, " ")
      .replace(/[\u2014\u2013]/g, "-")
      .replace(/\b(?:\d{1,3}\.){3}\d{1,3}(?::\d{1,5})?\b/g, "")
      .replace(/\s+/g, " ")
      .trim();
    const cap = maxLen || 200;
    return s.length > cap ? s.slice(0, cap).trimEnd() : s;
  }

  function formatSpotShareCard(entry) {
    if (!entry) return "";
    const dimKey = String(entry.dimension || "overworld").toLowerCase();
    const dimLabel = (COORD_DIM_META[dimKey] || { label: "Overworld" }).label;
    const x = Math.trunc(Number(entry.x) || 0);
    const y = Math.trunc(Number(entry.y) || 0);
    const z = Math.trunc(Number(entry.z) || 0);
    const cleanLabel = scrubSpotExportField(entry.label || "Saved Spot", 80) || "Saved Spot";
    const lines = [
      cleanLabel + " [" + dimLabel + "]",
      "X " + x + "  Y " + y + "  Z " + z,
    ];
    // Always compute portal twin with Math.floor(coord / 8) so Overworld X=-1 -> Nether X=-1!
    const twin = computePortalTwin(dimKey, x, z);
    if (twin) {
      lines.push(formatPortalTwinText(twin));
    }
    const cleanNotes = scrubSpotExportField(entry.notes || "", 240);
    if (cleanNotes) {
      lines.push("Notes: " + cleanNotes);
    }
    return lines.join("\n");
  }

  function buildSpotsExportText(activeEntries) {
    const entries = Array.isArray(activeEntries) ? activeEntries : [];
    const header = [
      "My MyCraft Base Spots",
      "Total active spots: " + entries.length,
      "",
    ];
    const blocks = entries.map((entry) => formatSpotShareCard(entry)).filter(Boolean);
    return header.concat([blocks.join("\n\n")]).join("\n").trimEnd() + "\n";
  }

  function downloadSpotsTxt() {
    const activeEntries = Array.isArray(worldState.coordEntries) ? worldState.coordEntries : [];
    if (!activeEntries.length) {
      App.toast("Save a base spot first before downloading your spots list!", "info");
      return false;
    }
    const text = buildSpotsExportText(activeEntries);
    const blob = new Blob([text], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "my-mycraft-spots.txt";
    a.rel = "noopener";
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.setTimeout(() => {
      URL.revokeObjectURL(url);
    }, 1000);
    App.toast("Saved my-mycraft-spots.txt to your device!", "success");
    return true;
  }

  function computeCoordDistance(spotA, spotB) {
    if (!spotA || !spotB) {
      return { comparable: false, reason: "Pick two saved spots to calculate horizontal distance." };
    }
    if (spotA.entry_group_id && spotB.entry_group_id && spotA.entry_group_id === spotB.entry_group_id) {
      return { comparable: false, same: true, reason: "Pick two different saved spots to measure distance!" };
    }
    const dimA = String(spotA.dimension || "overworld").toLowerCase();
    const dimB = String(spotB.dimension || "overworld").toLowerCase();

    if ((dimA === "end") !== (dimB === "end")) {
      return {
        comparable: false,
        reason: "Not comparable: The End cannot be measured in blocks against the Overworld or Nether.",
      };
    }

    const ax = Math.trunc(Number(spotA.x) || 0);
    const az = Math.trunc(Number(spotA.z) || 0);
    const bx = Math.trunc(Number(spotB.x) || 0);
    const bz = Math.trunc(Number(spotB.z) || 0);

    if (dimA === "end" && dimB === "end") {
      const blocks = Math.round(Math.hypot(bx - ax, bz - az));
      return {
        comparable: true,
        mode: "end",
        blocks,
        overworldBlocks: null,
        netherBlocks: null,
        savedBlocks: 0,
        summary: "Horizontal Distance: " + blocks + " blocks (The End)",
        shortcutText: "",
      };
    }

    const owAx = dimA === "nether" ? ax * 8 : ax;
    const owAz = dimA === "nether" ? az * 8 : az;
    const owBx = dimB === "nether" ? bx * 8 : bx;
    const owBz = dimB === "nether" ? bz * 8 : bz;

    const nAx = dimA === "overworld" ? Math.floor(ax / 8) : ax;
    const nAz = dimA === "overworld" ? Math.floor(az / 8) : az;
    const nBx = dimB === "overworld" ? Math.floor(bx / 8) : bx;
    const nBz = dimB === "overworld" ? Math.floor(bz / 8) : bz;

    const overworldBlocks = Math.round(Math.hypot(owBx - owAx, owBz - owAz));
    const netherBlocks = Math.round(Math.hypot(nBx - nAx, nBz - nAz));
    const savedBlocks = Math.max(0, overworldBlocks - netherBlocks);

    if (dimA === "nether" && dimB === "nether") {
      return {
        comparable: true,
        mode: "nether",
        blocks: netherBlocks,
        overworldBlocks,
        netherBlocks,
        savedBlocks,
        summary: "Horizontal Distance: " + netherBlocks + " blocks (Nether)",
        shortcutText: "Nether Shortcut Estimate: saves ~" + savedBlocks + " blocks vs Overworld (" + overworldBlocks + " blocks)",
      };
    }

    const labelPrefix = dimA === dimB ? "Horizontal Distance: " : "Normalized Overworld Distance: ";
    return {
      comparable: true,
      mode: dimA === dimB ? "overworld" : "overworld_nether",
      blocks: overworldBlocks,
      overworldBlocks,
      netherBlocks,
      savedBlocks,
      summary: labelPrefix + overworldBlocks + " blocks (" + netherBlocks + " blocks in Nether)",
      shortcutText: "Nether Shortcut Estimate: saves ~" + savedBlocks + " blocks",
    };
  }

  function syncCoordDistanceSelects() {
    const fromSel = document.getElementById("coordDistFromSelect");
    const toSel = document.getElementById("coordDistToSelect");
    const items = Array.isArray(worldState.coordEntries) ? worldState.coordEntries : [];
    if (!fromSel || !toSel) return;

    const prevFrom = worldState.coordDistFrom || fromSel.value;
    const prevTo = worldState.coordDistTo || toSel.value;

    [fromSel, toSel].forEach((sel) => {
      sel.textContent = "";
      if (!items.length) {
        const opt = document.createElement("option");
        opt.value = "";
        opt.textContent = "Save 2 spots to compare...";
        sel.appendChild(opt);
      } else {
        items.forEach((e) => {
          const opt = document.createElement("option");
          opt.value = e.entry_group_id || "";
          const dLbl = (COORD_DIM_META[e.dimension] || { label: e.dimension || "Overworld" }).label;
          opt.textContent = (e.label || "Spot") + " (" + dLbl + ": " + e.x + ", " + e.z + ")";
          sel.appendChild(opt);
        });
      }
    });

    if (items.length) {
      fromSel.value = items.some((e) => e.entry_group_id === prevFrom)
        ? prevFrom
        : (items[0].entry_group_id || "");
      const defaultTo = items.length > 1 ? (items[1].entry_group_id || "") : (items[0].entry_group_id || "");
      toSel.value = items.some((e) => e.entry_group_id === prevTo)
        ? prevTo
        : defaultTo;
      worldState.coordDistFrom = fromSel.value;
      worldState.coordDistTo = toSel.value;
    } else {
      worldState.coordDistFrom = "";
      worldState.coordDistTo = "";
    }

    renderCoordDistance();
  }

  function renderCoordDistance() {
    const out = document.getElementById("coordDistResult");
    if (!out) return;
    out.textContent = "";

    const items = Array.isArray(worldState.coordEntries) ? worldState.coordEntries : [];
    if (items.length < 2) {
      const p = document.createElement("span");
      p.className = "helper-note";
      p.textContent = "Save at least 2 spots to calculate block distance and Nether travel savings!";
      out.appendChild(p);
      return;
    }

    const spotA = items.find((e) => e.entry_group_id === worldState.coordDistFrom);
    const spotB = items.find((e) => e.entry_group_id === worldState.coordDistTo);
    const calc = computeCoordDistance(spotA, spotB);

    if (!calc.comparable) {
      const pill = document.createElement("span");
      pill.className = "status-pill " + (calc.same ? "status-purple" : "status-blush");
      pill.textContent = calc.same ? "Same Spot" : "Non-Comparable";
      const txt = document.createElement("span");
      txt.textContent = calc.reason;
      out.appendChild(pill);
      out.appendChild(txt);
      return;
    }

    const mainPill = document.createElement("span");
    mainPill.className = "status-pill status-teal";
    mainPill.textContent = calc.summary;
    out.appendChild(mainPill);

    if (calc.shortcutText) {
      const savePill = document.createElement("span");
      savePill.className = "status-pill status-amber";
      savePill.textContent = calc.shortcutText;
      out.appendChild(savePill);
    }
  }

  function parseStrictInt(raw) {
    const s = String(raw == null ? "" : raw).trim();
    if (!/^-?\d+$/.test(s)) return null;
    const n = Number(s);
    if (!Number.isSafeInteger(n)) return null;
    return n;
  }

  function updateCoordPortalPreview() {
    const preview = document.getElementById("coordPortalPreview");
    if (!preview) return;
    const dim = String((document.getElementById("coordDimSelect") || {}).value || "overworld");
    const x = parseStrictInt((document.getElementById("coordXInput") || {}).value);
    const z = parseStrictInt((document.getElementById("coordZInput") || {}).value);
    if (dim === "end") {
      preview.textContent = "The End does not link to Nether Portals.";
      return;
    }
    const twin = computePortalTwin(dim, x, z);
    if (!twin) {
      preview.textContent = "Type X and Z to preview your matching Nether Portal twin coordinates!";
      return;
    }
    preview.textContent = formatPortalTwinText(twin);
  }

  function renderCoordEditBanner() {
    const banner = document.getElementById("coordEditBanner");
    const textEl = document.getElementById("coordEditBannerText");
    const saveBtn = document.getElementById("saveCoordBtn");
    const editing = worldState.coordEditing;
    if (banner) banner.classList.toggle("hidden", !editing);
    if (textEl) {
      textEl.textContent = editing
        ? ("Moving / updating \"" + editing.label + "\" (rev " + editing.revision + "). Previous coords stay safe in Move History!")
        : "";
    }
    if (saveBtn) {
      saveBtn.textContent = editing ? "Save Move!" : "Save Spot!";
    }
  }

  function renderCoordConflictBox() {
    const box = document.getElementById("coordConflictBox");
    if (!box) return;
    const conflict = worldState.coordConflict;
    box.textContent = "";
    if (!conflict) {
      box.classList.add("hidden");
      return;
    }
    box.classList.remove("hidden");

    const msg = document.createElement("p");
    msg.className = "muted-copy";
    const strong = document.createElement("strong");
    strong.textContent = "Hold on! This spot changed somewhere else: ";
    msg.appendChild(strong);
    msg.appendChild(document.createTextNode(
      conflict.message || "Your unsaved edits are still right here in the boxes below."
    ));
    box.appendChild(msg);

    const cur = conflict.current;
    if (cur) {
      const curLine = document.createElement("p");
      curLine.className = "helper-note";
      const dLabel = (COORD_DIM_META[cur.dimension] || { label: cur.dimension || "Overworld" }).label;
      curLine.textContent =
        "Latest saved version (rev " + (cur.revision || 1) + "): " +
        (cur.label || "Spot") + " in " + dLabel + " at X " + cur.x + " Y " + cur.y + " Z " + cur.z +
        (cur.notes ? (" (" + cur.notes + ")") : "");
      box.appendChild(curLine);
    }

    const actions = document.createElement("div");
    actions.className = "form-actions-row";

    if (cur) {
      const keepDraftBtn = document.createElement("button");
      keepDraftBtn.type = "button";
      keepDraftBtn.className = "btn btn-teal btn-sm";
      keepDraftBtn.textContent = "Keep My Draft & Sync Version";
      keepDraftBtn.addEventListener("click", () => {
        worldState.coordEditing = {
          entry_group_id: cur.entry_group_id,
          label: cur.label || "Spot",
          revision: Number(cur.revision || 1),
          updated_at: cur.updated_at || "",
          updated_at_ts: cur.updated_at_ts,
        };
        worldState.coordConflict = null;
        renderCoordEditBanner();
        renderCoordConflictBox();
        App.toast("Version synced! Tap Save Move! to save your draft.", "info");
      });
      actions.appendChild(keepDraftBtn);

      const loadLatestBtn = document.createElement("button");
      loadLatestBtn.type = "button";
      loadLatestBtn.className = "btn btn-ghost btn-sm";
      loadLatestBtn.textContent = "Load Latest Values";
      loadLatestBtn.addEventListener("click", () => {
        startEditingCoord(cur);
        worldState.coordConflict = null;
        renderCoordConflictBox();
        App.toast("Loaded the latest saved coords.", "info");
      });
      actions.appendChild(loadLatestBtn);
    }

    const dismissBtn = document.createElement("button");
    dismissBtn.type = "button";
    dismissBtn.className = "btn btn-ghost btn-sm";
    dismissBtn.textContent = "Dismiss";
    dismissBtn.addEventListener("click", () => {
      worldState.coordConflict = null;
      renderCoordConflictBox();
    });
    actions.appendChild(dismissBtn);

    box.appendChild(actions);
  }

  function setCoordFormOpen(open) {
    worldState.coordFormOpen = Boolean(open);
    const wrap = document.getElementById("worldCoordFormWrap");
    const btn = document.getElementById("toggleCoordFormBtn");
    if (wrap) wrap.classList.toggle("hidden", !worldState.coordFormOpen);
    if (btn) {
      btn.setAttribute("aria-expanded", worldState.coordFormOpen ? "true" : "false");
      btn.textContent = worldState.coordFormOpen ? "Hide Add Form" : "+ Add Spot";
    }
  }

  function setCoordDistOpen(open) {
    worldState.coordDistOpen = Boolean(open);
    const box = document.getElementById("coordDistanceBox");
    const btn = document.getElementById("toggleCoordDistBtn");
    if (box) box.classList.toggle("hidden", !worldState.coordDistOpen);
    if (btn) {
      btn.setAttribute("aria-expanded", worldState.coordDistOpen ? "true" : "false");
      btn.classList.toggle("is-selected", worldState.coordDistOpen);
    }
  }

  function selectWorldSection(sec) {
    const allowed = ["coords", "style", "friends", "brain"];
    worldState.activeWorldSection = allowed.indexOf(sec) !== -1 ? sec : "coords";
    document.querySelectorAll(".world-sec-btn[data-world-sec]").forEach((btn) => {
      const active = btn.getAttribute("data-world-sec") === worldState.activeWorldSection;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });
    document.querySelectorAll(".world-section-panel[data-world-panel]").forEach((panel) => {
      const active = panel.getAttribute("data-world-panel") === worldState.activeWorldSection;
      panel.classList.toggle("hidden", !active);
    });
  }

  function startEditingCoord(entry) {
    if (!entry || !entry.entry_group_id) return;
    selectWorldSection("coords");
    setCoordFormOpen(true);
    worldState.coordEditing = {
      entry_group_id: entry.entry_group_id,
      label: entry.label || "Spot",
      revision: Number(entry.revision || 1),
      updated_at: entry.updated_at || "",
      updated_at_ts: entry.updated_at_ts,
    };
    worldState.coordConflict = null;
    const lbl = document.getElementById("coordLabelInput");
    const dim = document.getElementById("coordDimSelect");
    const tag = document.getElementById("coordTagSelect");
    const xEl = document.getElementById("coordXInput");
    const yEl = document.getElementById("coordYInput");
    const zEl = document.getElementById("coordZInput");
    const notesEl = document.getElementById("coordNotesInput");
    if (lbl) lbl.value = entry.label || "";
    if (dim) dim.value = entry.dimension || "overworld";
    if (tag) tag.value = entry.tag || "base";
    if (xEl) xEl.value = String(entry.x);
    if (yEl) yEl.value = String(entry.y);
    if (zEl) zEl.value = String(entry.z);
    if (notesEl) notesEl.value = entry.notes || "";
    renderCoordEditBanner();
    renderCoordConflictBox();
    updateCoordPortalPreview();
    const card = document.getElementById("worldJournalCard");
    if (card && card.scrollIntoView) card.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function cancelEditingCoord() {
    worldState.coordEditing = null;
    worldState.coordConflict = null;
    renderCoordEditBanner();
    renderCoordConflictBox();
  }

  async function loadWorldCoords() {
    // R29-D: Always fetch unfiltered active coords (no ?dimension= / ?tag=) so dimension pill counts
    // stay accurate across all dimensions AND Save Spots (.txt) exports all active spots while filtered!
    const params = [];
    if (worldState.coordShowHistory) {
      params.push("include_history=1");
    }
    if (worldState.archivedOpen) {
      params.push("include_archived=1");
    }
    const qs = params.length ? ("?" + params.join("&")) : "";
    const res = await App.api("/api/aux/world/coords" + qs);
    if (!res.ok || !res.data) return;
    const rawEntries = Array.isArray(res.data.entries) ? res.data.entries : [];
    // Keep active list & distance dropdowns strictly free of archived spots
    worldState.coordEntries = rawEntries.filter((e) => !e.archived);
    worldState.archivedCoords = Array.isArray(res.data.archived_entries) ? res.data.archived_entries : [];
    worldState.archivedCount = Number(
      res.data.archived_count != null ? res.data.archived_count : worldState.archivedCoords.length
    );
    syncCoordDistanceSelects();
    renderWorldCoords();
    renderArchivedCoords();
  }

  async function runCoordArchiveAction(entry, action) {
    if (!entry || !entry.entry_group_id) return;
    const gid = entry.entry_group_id;
    const body = {
      confirm: true,
      expected_revision: Number(entry.revision || 1),
    };
    if (entry.updated_at_ts != null) {
      body.expected_updated_at = entry.updated_at_ts;
    } else if (entry.updated_at) {
      body.expected_updated_at = entry.updated_at;
    }

    const endpoint = "/api/aux/world/coords/" + encodeURIComponent(gid) + "/" + action;
    const res = await App.api(endpoint, { method: "POST", body });

    worldState.archiveArmedId = "";
    worldState.restoreArmedId = "";
    window.clearTimeout(worldState.archiveArmTimer);

    if (res.status === 409) {
      App.toast("This spot changed elsewhere! Reloading latest version before trying again.", "warn");
      await loadWorldCoords();
      return;
    }

    if (res.ok) {
      App.orbAction("success", "spark", action === "archive" ? "Spot archived" : "Spot restored!");
      App.toast(
        action === "archive"
          ? "Moved to Archived spots! You can restore it anytime."
          : "Spot restored to your active Base Locations!",
        "success"
      );
      await loadWorldCoords();
    } else {
      App.toast((res.data && (res.data.message || res.data.error)) || "Could not update that spot right now.", "error");
      await loadWorldCoords();
    }
  }

  function renderArchivedCoords() {
    const wrap = document.getElementById("archivedCoordsWrap");
    const btn = document.getElementById("toggleArchivedCoordsBtn");
    const list = document.getElementById("archivedCoordsList");
    if (!wrap || !btn || !list) return;

    const count = Math.max(worldState.archivedCount, worldState.archivedCoords.length);
    wrap.classList.toggle("hidden", count === 0);
    btn.textContent = (worldState.archivedOpen ? "Hide archived spots (" : "Archived spots (") + count + ")";
    btn.setAttribute("aria-expanded", worldState.archivedOpen ? "true" : "false");
    list.classList.toggle("hidden", !worldState.archivedOpen);
    list.textContent = "";

    if (!worldState.archivedOpen) return;

    if (!worldState.archivedCoords.length) {
      const p = document.createElement("p");
      p.className = "helper-note";
      p.textContent = "No archived spots.";
      list.appendChild(p);
      return;
    }

    worldState.archivedCoords.forEach((entry) => {
      const card = document.createElement("article");
      card.className = "coord-card is-archived";
      card.setAttribute("data-archived-group", entry.entry_group_id || "");

      const head = document.createElement("div");
      head.className = "card-head-row";
      const title = document.createElement("h4");
      title.className = "coord-title";
      title.textContent = entry.label || "Archived Spot";

      const badges = document.createElement("div");
      badges.className = "chip-row";
      const dimKey = String(entry.dimension || "overworld").toLowerCase();
      const dimMeta = COORD_DIM_META[dimKey] || { label: entry.dimension || "Overworld", cls: "status-teal" };
      const dimPill = document.createElement("span");
      dimPill.className = "status-pill coord-dim-pill dim-" + (dimKey === "nether" ? "nether" : dimKey === "end" ? "end" : "overworld") + " " + dimMeta.cls;
      dimPill.textContent = dimMeta.label;
      badges.appendChild(dimPill);
      const archPill = document.createElement("span");
      archPill.className = "status-pill status-amber";
      archPill.textContent = "Archived";
      badges.appendChild(archPill);

      head.appendChild(title);
      head.appendChild(badges);
      card.appendChild(head);

      const coordsCode = document.createElement("code");
      coordsCode.className = "coord-nums";
      coordsCode.textContent = "X " + entry.x + "  Y " + entry.y + "  Z " + entry.z;
      card.appendChild(coordsCode);

      if (entry.notes) {
        const noteP = document.createElement("p");
        noteP.className = "muted-copy";
        noteP.textContent = entry.notes;
        card.appendChild(noteP);
      }

      const actions = document.createElement("div");
      actions.className = "vault-actions-row";
      const armed = worldState.restoreArmedId === entry.entry_group_id;
      const restoreBtn = document.createElement("button");
      restoreBtn.type = "button";
      restoreBtn.className = "btn " + (armed ? "btn-teal" : "btn-ghost") + " btn-sm";
      restoreBtn.setAttribute("data-coord-restore", entry.entry_group_id || "");
      restoreBtn.textContent = armed ? "Tap Again to Restore" : "Restore";
      restoreBtn.addEventListener("click", () => {
        if (worldState.restoreArmedId !== entry.entry_group_id) {
          worldState.restoreArmedId = entry.entry_group_id;
          worldState.archiveArmedId = "";
          window.clearTimeout(worldState.archiveArmTimer);
          worldState.archiveArmTimer = window.setTimeout(() => {
            worldState.restoreArmedId = "";
            renderArchivedCoords();
          }, 4500);
          renderArchivedCoords();
          return;
        }
        runCoordArchiveAction(entry, "restore");
      });
      actions.appendChild(restoreBtn);
      card.appendChild(actions);

      list.appendChild(card);
    });
  }

  const COORD_DIM_PILL_LABELS = {
    all: "All",
    overworld: "Overworld",
    nether: "Nether",
    end: "The End",
  };

  function computeCoordDimCounts(activeEntries) {
    const entries = Array.isArray(activeEntries) ? activeEntries.filter((e) => e && !e.archived) : [];
    const counts = { all: entries.length, overworld: 0, nether: 0, end: 0 };
    entries.forEach((entry) => {
      const d = String(entry.dimension || "overworld").toLowerCase();
      if (d === "nether") counts.nether += 1;
      else if (d === "end") counts.end += 1;
      else counts.overworld += 1;
    });
    return counts;
  }

  function updateCoordDimCounts(allItems) {
    const counts = computeCoordDimCounts(allItems);
    const bar = document.getElementById("coordDimFilters");
    if (!bar) return counts;
    bar.querySelectorAll("[data-coord-dim]").forEach((btn) => {
      const dim = btn.getAttribute("data-coord-dim") || "all";
      const baseLabel = COORD_DIM_PILL_LABELS[dim] || dim;
      const n = Object.prototype.hasOwnProperty.call(counts, dim) ? counts[dim] : 0;
      btn.textContent = baseLabel + " (" + n + ")";
      const selected = dim === (worldState.coordDimFilter || "all");
      btn.classList.toggle("is-selected", selected);
      btn.setAttribute("aria-pressed", selected ? "true" : "false");
    });
    return counts;
  }

  function renderWorldCoords() {
    const list = document.getElementById("worldCoordsList");
    const badge = document.getElementById("worldCoordsCount");
    const allItems = Array.isArray(worldState.coordEntries) ? worldState.coordEntries : [];
    updateCoordDimCounts(allItems);

    const dimFilter = String(worldState.coordDimFilter || "all").toLowerCase();
    const tagFilter = String(worldState.coordTagFilter || "all").toLowerCase();
    const q = String(worldState.coordSearchQuery || "").trim().toLowerCase();
    const items = allItems.filter((entry) => {
      if (dimFilter !== "all" && String(entry.dimension || "overworld").toLowerCase() !== dimFilter) {
        return false;
      }
      if (tagFilter !== "all" && String(entry.tag || "other").toLowerCase() !== tagFilter) {
        return false;
      }
      if (q) {
        const hay = [entry.label, entry.notes, entry.tag, entry.dimension]
          .filter(Boolean)
          .join(" ")
          .toLowerCase();
        if (hay.indexOf(q) === -1) return false;
      }
      return true;
    });

    const isFiltered = dimFilter !== "all" || tagFilter !== "all" || Boolean(q);
    const activeCount = allItems.length;
    if (badge) {
      badge.classList.toggle("hidden", activeCount === 0);
      if (isFiltered && items.length !== activeCount) {
        badge.textContent = items.length + " of " + activeCount + " spots";
      } else {
        badge.textContent = items.length + (items.length === 1 ? " spot" : " spots");
      }
    }
    const exportBtn = document.getElementById("exportCoordsTxtBtn");
    if (exportBtn) {
      exportBtn.disabled = activeCount === 0;
      exportBtn.classList.toggle("hidden", activeCount === 0);
      exportBtn.title = activeCount === 0
        ? "Save at least 1 active base spot to download your .txt list."
        : "Download your active MyCraft spots as my-mycraft-spots.txt (local only).";
    }
    // R30 Human UX Pass 5: hide Search & Filter when 0 spots and Distance when <2 spots
    const filtersBtn = document.getElementById("toggleCoordFiltersBtn");
    const filtersDrawer = document.getElementById("coordFiltersDrawer");
    if (filtersBtn) filtersBtn.classList.toggle("hidden", activeCount === 0);
    if (filtersDrawer && activeCount === 0) {
      filtersDrawer.classList.add("hidden");
      if (filtersBtn) filtersBtn.setAttribute("aria-expanded", "false");
    }
    const distBtn = document.getElementById("toggleCoordDistBtn");
    const distBox = document.getElementById("coordDistanceBox");
    if (distBtn) distBtn.classList.toggle("hidden", activeCount < 2);
    if (distBox && activeCount < 2) {
      distBox.classList.add("hidden");
      worldState.coordDistOpen = false;
      if (distBtn) distBtn.setAttribute("aria-expanded", "false");
    }
    if (!list) return;
    list.textContent = "";

    if (!items.length) {
      const empty = document.createElement("div");
      empty.className = "empty-state";
      const h = document.createElement("h4");
      h.className = "empty-title";
      h.textContent = (q || worldState.coordDimFilter !== "all" || worldState.coordTagFilter !== "all")
        ? "No saved spots match that search or filter yet."
        : "No spots saved yet!";
      const p = document.createElement("p");
      p.className = "muted-copy";
      p.textContent = q
        ? "Try a different spot name, tag, or clear the search box!"
        : "No spots saved yet! Tap + Add Spot to save your base or Nether portal.";
      empty.appendChild(h);
      empty.appendChild(p);

      if (!q && worldState.coordDimFilter === "all" && worldState.coordTagFilter === "all") {
        const actions = document.createElement("div");
        actions.className = "empty-actions";
        const starterBtn = document.createElement("button");
        starterBtn.type = "button";
        starterBtn.className = "btn btn-primary btn-sm";
        starterBtn.textContent = "Fill Starter Base Example";
        starterBtn.addEventListener("click", () => {
          setCoordFormOpen(true);
          const lbl = document.getElementById("coordLabelInput");
          const dim = document.getElementById("coordDimSelect");
          const tag = document.getElementById("coordTagSelect");
          const xEl = document.getElementById("coordXInput");
          const yEl = document.getElementById("coordYInput");
          const zEl = document.getElementById("coordZInput");
          const notesEl = document.getElementById("coordNotesInput");
          if (lbl) lbl.value = "Main Survival Base";
          if (dim) dim.value = "overworld";
          if (tag) tag.value = "base";
          if (xEl) xEl.value = "128";
          if (yEl) yEl.value = "70";
          if (zEl) zEl.value = "-256";
          if (notesEl) notesEl.value = "Near spawn tower";
          updateCoordPortalPreview();
          if (lbl) lbl.focus();
        });
        actions.appendChild(starterBtn);
        empty.appendChild(actions);
      }
      list.appendChild(empty);
      return;
    }

    items.forEach((entry) => {
      const card = document.createElement("article");
      card.className = "coord-card";
      card.setAttribute("data-coord-group", entry.entry_group_id || "");
      card.setAttribute("data-dim", entry.dimension || "overworld");

      const head = document.createElement("div");
      head.className = "card-head-row";

      const titleWrap = document.createElement("div");
      const title = document.createElement("h4");
      title.className = "coord-title";
      title.textContent = entry.label || "Saved Spot";
      titleWrap.appendChild(title);

      const badges = document.createElement("div");
      badges.className = "chip-row";
      const dimKey = String(entry.dimension || "overworld").toLowerCase();
      const dimMeta = COORD_DIM_META[dimKey] || { label: entry.dimension || "Overworld", cls: "status-teal" };
      const dimPill = document.createElement("span");
      dimPill.className = "status-pill coord-dim-pill dim-" + (dimKey === "nether" ? "nether" : dimKey === "end" ? "end" : "overworld") + " " + dimMeta.cls;
      dimPill.textContent = dimMeta.label;
      badges.appendChild(dimPill);

      const tagPill = document.createElement("span");
      tagPill.className = "status-pill status-purple";
      tagPill.textContent = entry.tag || "other";
      badges.appendChild(tagPill);

      if (Number(entry.revision || 1) > 1) {
        const revPill = document.createElement("span");
        revPill.className = "status-pill status-amber";
        revPill.textContent = "rev " + entry.revision;
        badges.appendChild(revPill);
      }

      head.appendChild(titleWrap);
      head.appendChild(badges);
      card.appendChild(head);

      const coordsRow = document.createElement("div");
      coordsRow.className = "coord-nums-row";
      const coordsCode = document.createElement("code");
      coordsCode.className = "coord-nums";
      coordsCode.textContent = "X " + entry.x + "  Y " + entry.y + "  Z " + entry.z;
      coordsRow.appendChild(coordsCode);

      const twin = entry.portal_twin || computePortalTwin(entry.dimension, Number(entry.x), Number(entry.z));
      if (twin) {
        const twinPill = document.createElement("span");
        twinPill.className = "status-pill status-teal coord-twin-pill";
        twinPill.textContent = formatPortalTwinText(twin);
        coordsRow.appendChild(twinPill);
      }
      card.appendChild(coordsRow);

      if (entry.notes) {
        const noteP = document.createElement("p");
        noteP.className = "muted-copy";
        noteP.textContent = entry.notes;
        card.appendChild(noteP);
      }

      const actions = document.createElement("div");
      actions.className = "vault-actions-row";

      const shareBtn = document.createElement("button");
      shareBtn.type = "button";
      shareBtn.className = "btn btn-ghost btn-sm";
      shareBtn.setAttribute("data-coord-share", entry.entry_group_id || "");
      shareBtn.textContent = "Copy Spot Card";
      shareBtn.addEventListener("click", () => {
        copyStaticText(formatSpotShareCard(entry), "spot card");
      });
      actions.appendChild(shareBtn);

      const tpCmd = formatTpCommand(entry);
      const tpBtn = document.createElement("button");
      tpBtn.type = "button";
      tpBtn.className = "btn btn-ghost btn-sm";
      tpBtn.setAttribute("data-coord-tp", tpCmd);
      tpBtn.textContent = "Copy " + tpCmd;
      tpBtn.addEventListener("click", () => {
        copyStaticText(tpCmd, "/tp command");
      });
      actions.appendChild(tpBtn);

      const editBtn = document.createElement("button");
      editBtn.type = "button";
      editBtn.className = "btn btn-teal btn-sm";
      editBtn.textContent = "Edit / Move Base";
      editBtn.setAttribute("data-coord-edit", entry.entry_group_id || "");
      editBtn.addEventListener("click", () => startEditingCoord(entry));
      actions.appendChild(editBtn);

      const archArmed = worldState.archiveArmedId === entry.entry_group_id;
      const archBtn = document.createElement("button");
      archBtn.type = "button";
      archBtn.className = "btn " + (archArmed ? "btn-danger" : "btn-ghost") + " btn-sm";
      archBtn.setAttribute("data-coord-archive", entry.entry_group_id || "");
      archBtn.textContent = archArmed ? "Tap Again to Archive" : "Archive";
      archBtn.addEventListener("click", () => {
        if (worldState.archiveArmedId !== entry.entry_group_id) {
          worldState.archiveArmedId = entry.entry_group_id;
          worldState.restoreArmedId = "";
          window.clearTimeout(worldState.archiveArmTimer);
          worldState.archiveArmTimer = window.setTimeout(() => {
            worldState.archiveArmedId = "";
            renderWorldCoords();
          }, 4500);
          renderWorldCoords();
          return;
        }
        runCoordArchiveAction(entry, "archive");
      });
      actions.appendChild(archBtn);

      card.appendChild(actions);

      if (worldState.coordShowHistory) {
        const hist = Array.isArray(entry.history) ? entry.history : [];
        const histWrap = document.createElement("div");
        histWrap.className = "coord-history-list";
        const histTitle = document.createElement("span");
        histTitle.className = "plan-label";
        histTitle.textContent = "Move History";
        histWrap.appendChild(histTitle);

        if (!hist.length) {
          const noneP = document.createElement("p");
          noneP.className = "helper-note";
          noneP.textContent = "No earlier moves yet (original location).";
          histWrap.appendChild(noneP);
        } else {
          hist.forEach((old) => {
            const row = document.createElement("div");
            row.className = "coord-history-item";
            const oldDim = (COORD_DIM_META[old.dimension] || { label: old.dimension || "Overworld" }).label;
            row.textContent =
              "rev " + (old.revision || 1) + ": " + oldDim + " X " + old.x + " Y " + old.y + " Z " + old.z +
              (old.notes ? (" - " + old.notes) : "");
            histWrap.appendChild(row);
          });
        }
        card.appendChild(histWrap);
      }

      list.appendChild(card);
    });
  }

  async function handleCoordSubmit(e) {
    e.preventDefault();
    const lblEl = document.getElementById("coordLabelInput");
    const dimEl = document.getElementById("coordDimSelect");
    const tagEl = document.getElementById("coordTagSelect");
    const xEl = document.getElementById("coordXInput");
    const yEl = document.getElementById("coordYInput");
    const zEl = document.getElementById("coordZInput");
    const notesEl = document.getElementById("coordNotesInput");
    const saveBtn = document.getElementById("saveCoordBtn");

    const label = String((lblEl && lblEl.value) || "").trim();
    const dimension = String((dimEl && dimEl.value) || "overworld").trim();
    const tag = String((tagEl && tagEl.value) || "base").trim();
    const x = parseStrictInt(xEl && xEl.value);
    const y = parseStrictInt(yEl && yEl.value);
    const z = parseStrictInt(zEl && zEl.value);
    const notes = String((notesEl && notesEl.value) || "").trim();

    if (!label) {
      App.toast("Give this spot a name first!", "warn");
      return;
    }
    if (x === null || x < -30000000 || x > 30000000) {
      App.toast("X must be a whole number between -30000000 and 30000000.", "warn");
      return;
    }
    if (y === null || y < -64 || y > 320) {
      App.toast("Y must be a whole number between -64 and 320.", "warn");
      return;
    }
    if (z === null || z < -30000000 || z > 30000000) {
      App.toast("Z must be a whole number between -30000000 and 30000000.", "warn");
      return;
    }

    const editing = worldState.coordEditing;
    if (saveBtn) {
      saveBtn.disabled = true;
      saveBtn.textContent = editing ? "Saving Move..." : "Saving...";
    }

    let res;
    if (editing && editing.entry_group_id) {
      const payload = {
        label,
        dimension,
        x,
        y,
        z,
        tag,
        notes,
        expected_revision: editing.revision,
      };
      if (editing.updated_at_ts != null) {
        payload.expected_updated_at = editing.updated_at_ts;
      } else if (editing.updated_at) {
        payload.expected_updated_at = editing.updated_at;
      }
      res = await App.api("/api/aux/world/coords/" + encodeURIComponent(editing.entry_group_id), {
        method: "PUT",
        body: payload,
      });
    } else {
      res = await App.api("/api/aux/world/coords", {
        method: "POST",
        body: { label, dimension, x, y, z, tag, notes },
      });
    }

    if (saveBtn) {
      saveBtn.disabled = false;
      saveBtn.textContent = worldState.coordEditing ? "Save Move!" : "Save Spot!";
    }

    if (res.status === 409) {
      // Keep the user's unsaved form draft 100% intact!
      setCoordFormOpen(true);
      worldState.coordConflict = {
        message: (res.data && res.data.message) || "Another tab or device updated this spot first.",
        current: (res.data && res.data.current) || null,
      };
      renderCoordConflictBox();
      App.toast("Conflict detected! Your draft was kept safe.", "warn");
      return;
    }

    if (res.ok) {
      worldState.coordEditing = null;
      worldState.coordConflict = null;
      if (lblEl) lblEl.value = "";
      if (xEl) xEl.value = "";
      if (yEl) yEl.value = "";
      if (zEl) zEl.value = "";
      if (notesEl) notesEl.value = "";
      renderCoordEditBanner();
      renderCoordConflictBox();
      updateCoordPortalPreview();
      App.orbAction("success", "spark", editing ? "Base moved!" : "Spot saved!");
      App.toast(editing ? "Base moved! Old coords kept in Move History." : "Saved to your MyCraft World Journal!", "success");
      loadWorldCoords();
    } else {
      App.toast((res.data && (res.data.message || res.data.error)) || "Could not save those coordinates right now.", "error");
    }
  }

  /* ========================
     R5-D: PURE STATIC COPY-ONLY MYCRAFT STYLE HELPER
     ======================== */
  function copyStaticText(text, label) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(() => {
        App.toast("Copied " + label + "!", "success");
      }).catch(() => {
        App.toast(text, "info");
      });
    } else {
      App.toast(text, "info");
    }
  }

  function makeSelectField(labelText, options, currentVal, onChange) {
    const fg = document.createElement("div");
    fg.className = "field-group";
    const lbl = document.createElement("span");
    lbl.className = "field-label-sm";
    lbl.textContent = labelText;
    const sel = document.createElement("select");
    sel.className = "select-input";
    sel.setAttribute("aria-label", labelText);
    options.forEach((o) => {
      const opt = document.createElement("option");
      opt.value = o.id;
      opt.textContent = o.label;
      if (o.id === currentVal) opt.selected = true;
      sel.appendChild(opt);
    });
    sel.addEventListener("change", () => onChange(sel.value));
    fg.appendChild(lbl);
    fg.appendChild(sel);
    return fg;
  }

  function renderStyleHelper() {
    const body = document.getElementById("styleHelperBody");
    if (!body) return;
    body.textContent = "";

    document.querySelectorAll("#styleHelperTabs [data-style-tab]").forEach((btn) => {
      const active = btn.getAttribute("data-style-tab") === worldState.styleTab;
      btn.classList.toggle("is-selected", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });

    if (worldState.styleTab === "trim") {
      const grid = document.createElement("div");
      grid.className = "style-select-grid";
      grid.appendChild(makeSelectField("Armor Piece", STYLE_TRIM_PIECES, worldState.trimPiece, (v) => { worldState.trimPiece = v; renderStyleHelper(); }));
      grid.appendChild(makeSelectField("Trim Pattern", STYLE_TRIM_PATTERNS, worldState.trimPattern, (v) => { worldState.trimPattern = v; renderStyleHelper(); }));
      grid.appendChild(makeSelectField("Trim Material", STYLE_TRIM_MATERIALS, worldState.trimMaterial, (v) => { worldState.trimMaterial = v; renderStyleHelper(); }));
      body.appendChild(grid);

      const javaCmd =
        '/give @s minecraft:' + worldState.trimPiece +
        '[minecraft:trim={material:"minecraft:' + worldState.trimMaterial +
        '",pattern:"minecraft:' + worldState.trimPattern + '"}] 1';

      const pieceObj = STYLE_TRIM_PIECES.find((x) => x.id === worldState.trimPiece) || STYLE_TRIM_PIECES[0];
      const patObj = STYLE_TRIM_PATTERNS.find((x) => x.id === worldState.trimPattern) || STYLE_TRIM_PATTERNS[0];
      const matObj = STYLE_TRIM_MATERIALS.find((x) => x.id === worldState.trimMaterial) || STYLE_TRIM_MATERIALS[0];

      const javaCard = document.createElement("div");
      javaCard.className = "style-output-card";
      const jRow = document.createElement("div");
      jRow.className = "playsound-row";
      const jMeta = document.createElement("div");
      jMeta.className = "playsound-meta";
      const jLbl = document.createElement("span");
      jLbl.className = "playsound-label";
      jLbl.textContent = "Java 1.21.5+ Command (Copy Only)";
      const jCode = document.createElement("code");
      jCode.className = "playsound-cmd";
      jCode.textContent = javaCmd;
      jMeta.appendChild(jLbl);
      jMeta.appendChild(jCode);
      const jBtn = document.createElement("button");
      jBtn.type = "button";
      jBtn.className = "btn btn-teal btn-sm playsound-copy-btn";
      jBtn.textContent = "Copy";
      jBtn.addEventListener("click", () => copyStaticText(javaCmd, "Java 1.21.5+ Trim command"));
      jRow.appendChild(jMeta);
      jRow.appendChild(jBtn);
      javaCard.appendChild(jRow);

      const bedNote = document.createElement("p");
      bedNote.className = "helper-note";
      bedNote.textContent =
        "Bedrock Smithing Table Recipe: Put " + patObj.label + " Smithing Template + " + pieceObj.label + " + " + matObj.label + " into a Smithing Table!";
      javaCard.appendChild(bedNote);
      body.appendChild(javaCard);
      return;
    }

    if (worldState.styleTab === "banner") {
      const grid = document.createElement("div");
      grid.className = "style-select-grid";
      grid.appendChild(makeSelectField("Base Banner", STYLE_BANNER_COLORS, worldState.bannerBase, (v) => { worldState.bannerBase = v; renderStyleHelper(); }));
      grid.appendChild(makeSelectField("Pattern", STYLE_BANNER_PATTERNS, worldState.bannerPattern, (v) => { worldState.bannerPattern = v; renderStyleHelper(); }));
      grid.appendChild(makeSelectField("Pattern Dye", STYLE_BANNER_COLORS, worldState.bannerColor, (v) => { worldState.bannerColor = v; renderStyleHelper(); }));
      body.appendChild(grid);

      const javaCmd =
        '/give @s minecraft:' + worldState.bannerBase + '_banner' +
        '[minecraft:banner_patterns=[{pattern:"minecraft:' + worldState.bannerPattern +
        '",color:"' + worldState.bannerColor + '"}]] 1';

      const baseObj = STYLE_BANNER_COLORS.find((x) => x.id === worldState.bannerBase) || STYLE_BANNER_COLORS[0];
      const patObj = STYLE_BANNER_PATTERNS.find((x) => x.id === worldState.bannerPattern) || STYLE_BANNER_PATTERNS[0];
      const colObj = STYLE_BANNER_COLORS.find((x) => x.id === worldState.bannerColor) || STYLE_BANNER_COLORS[2];

      const card = document.createElement("div");
      card.className = "style-output-card";
      const row = document.createElement("div");
      row.className = "playsound-row";
      const meta = document.createElement("div");
      meta.className = "playsound-meta";
      const lbl = document.createElement("span");
      lbl.className = "playsound-label";
      lbl.textContent = "Java 1.21.5+ Banner Command (Copy Only)";
      const code = document.createElement("code");
      code.className = "playsound-cmd";
      code.textContent = javaCmd;
      meta.appendChild(lbl);
      meta.appendChild(code);
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn btn-teal btn-sm playsound-copy-btn";
      btn.textContent = "Copy";
      btn.addEventListener("click", () => copyStaticText(javaCmd, "Java 1.21.5+ Banner command"));
      row.appendChild(meta);
      row.appendChild(btn);
      card.appendChild(row);

      const loomNote = document.createElement("p");
      loomNote.className = "helper-note";
      loomNote.textContent =
        "Bedrock Loom Steps: Open a Loom with a " + baseObj.label + " Banner + " + colObj.label + " Dye + " + patObj.label + " pattern!";
      card.appendChild(loomNote);
      body.appendChild(card);
      return;
    }

    // Sign Colors palette (section sign for Bedrock/native signs + ampersand for chat plugins)
    const note = document.createElement("p");
    note.className = "helper-note";
    note.textContent = "Tap a code to copy! Use the section symbol for Bedrock signs, or & for server chat signs.";
    body.appendChild(note);

    const grid = document.createElement("div");
    grid.className = "style-color-grid";
    SIGN_COLORS.forEach((sc) => {
      const box = document.createElement("div");
      box.className = "sign-swatch-row";
      const head = document.createElement("div");
      head.className = "sign-swatch-head";
      const dot = document.createElement("span");
      dot.className = "swatch-dot " + sc.cls;
      const name = document.createElement("span");
      name.textContent = sc.label;
      head.appendChild(dot);
      head.appendChild(name);

      const btnRow = document.createElement("div");
      btnRow.className = "vault-actions-row";
      const secCode = "\u00A7" + sc.code;
      const ampCode = "&" + sc.code;
      const b1 = document.createElement("button");
      b1.type = "button";
      b1.className = "btn btn-ghost btn-sm";
      b1.textContent = "Copy " + secCode;
      b1.addEventListener("click", () => copyStaticText(secCode, sc.label + " (" + secCode + ")"));
      const b2 = document.createElement("button");
      b2.type = "button";
      b2.className = "btn btn-ghost btn-sm";
      b2.textContent = "Copy " + ampCode;
      b2.addEventListener("click", () => copyStaticText(ampCode, sc.label + " (" + ampCode + ")"));

      btnRow.appendChild(b1);
      btnRow.appendChild(b2);
      box.appendChild(head);
      box.appendChild(btnRow);
      grid.appendChild(box);
    });
    body.appendChild(grid);
  }

  /* ========================
     R21-B: 100% LOCAL IN-BROWSER BACKUP ZIP VERIFIER (Zero Beacon Upload, Strict CSP Safe)
     ======================== */
  const BACKUP_MAX_FILE_BYTES = 192 * 1024 * 1024;
  const BACKUP_MAX_ENTRIES = 256;
  const BACKUP_MAX_JSON_BYTES = 2 * 1024 * 1024;
  const BACKUP_MAX_SUMS_BYTES = 64 * 1024;
  const BACKUP_MAX_ENTRY_BYTES = 64 * 1024 * 1024;
  const BACKUP_MAX_TOTAL_UNCOMP = 192 * 1024 * 1024;
  const SHA256_LINE_RE = /^([0-9a-f]{64})  ([^\r\n]+)$/;
  const EXPECTED_TAKEOUT_FILES = [
    "MANIFEST.txt",
    "vault/index.json",
    "youtube/projects.json",
    "world/coords-active.json",
    "world/coords-archived.json",
    "badges/milestones.json",
  ];
  const EXPECTED_JSON_SET = new Set(EXPECTED_TAKEOUT_FILES.filter((f) => f.endsWith(".json")));
  const TEXT_EXT_RE = /\.(txt|json|md|csv)$/i;

  // R22-B: Streaming pure-JS FIPS 180-4 SHA-256 (O(1) RAM, works on plain HTTP & 64 MiB iPad media)
  const SHA256_K = new Uint32Array([
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
  ]);

  function sha256Create() {
    return {
      h: new Uint32Array([
        0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
        0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
      ]),
      buf: new Uint8Array(64),
      bufLen: 0,
      bytesLo: 0,
      bytesHi: 0,
      w: new Uint32Array(64),
    };
  }

  function sha256Compress(st, block, offset) {
    const w = st.w;
    for (let i = 0; i < 16; i += 1) {
      const j = offset + i * 4;
      w[i] = ((block[j] << 24) | (block[j + 1] << 16) | (block[j + 2] << 8) | block[j + 3]) >>> 0;
    }
    for (let i = 16; i < 64; i += 1) {
      const s0 = ((w[i - 15] >>> 7) | (w[i - 15] << 25)) ^ ((w[i - 15] >>> 18) | (w[i - 15] << 14)) ^ (w[i - 15] >>> 3);
      const s1 = ((w[i - 2] >>> 17) | (w[i - 2] << 15)) ^ ((w[i - 2] >>> 19) | (w[i - 2] << 13)) ^ (w[i - 2] >>> 10);
      w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
    }
    let a = st.h[0];
    let b = st.h[1];
    let c = st.h[2];
    let d = st.h[3];
    let e = st.h[4];
    let f = st.h[5];
    let g = st.h[6];
    let h = st.h[7];
    for (let i = 0; i < 64; i += 1) {
      const S1 = ((e >>> 6) | (e << 26)) ^ ((e >>> 11) | (e << 21)) ^ ((e >>> 25) | (e << 7));
      const ch = (e & f) ^ ((~e) & g);
      const temp1 = (h + S1 + ch + SHA256_K[i] + w[i]) >>> 0;
      const S0 = ((a >>> 2) | (a << 30)) ^ ((a >>> 13) | (a << 19)) ^ ((a >>> 22) | (a << 10));
      const maj = (a & b) ^ (a & c) ^ (b & c);
      const temp2 = (S0 + maj) >>> 0;
      h = g;
      g = f;
      f = e;
      e = (d + temp1) >>> 0;
      d = c;
      c = b;
      b = a;
      a = (temp1 + temp2) >>> 0;
    }
    st.h[0] = (st.h[0] + a) >>> 0;
    st.h[1] = (st.h[1] + b) >>> 0;
    st.h[2] = (st.h[2] + c) >>> 0;
    st.h[3] = (st.h[3] + d) >>> 0;
    st.h[4] = (st.h[4] + e) >>> 0;
    st.h[5] = (st.h[5] + f) >>> 0;
    st.h[6] = (st.h[6] + g) >>> 0;
    st.h[7] = (st.h[7] + h) >>> 0;
  }

  function sha256Update(st, bytes) {
    if (!bytes || !bytes.length) return;
    let pos = 0;
    const len = bytes.length;
    const prevLo = st.bytesLo;
    st.bytesLo = (st.bytesLo + len) >>> 0;
    if (st.bytesLo < prevLo) st.bytesHi = (st.bytesHi + 1) >>> 0;

    if (st.bufLen > 0) {
      const take = Math.min(64 - st.bufLen, len);
      st.buf.set(bytes.subarray(0, take), st.bufLen);
      st.bufLen += take;
      pos += take;
      if (st.bufLen === 64) {
        sha256Compress(st, st.buf, 0);
        st.bufLen = 0;
      }
    }
    while (pos + 64 <= len) {
      sha256Compress(st, bytes, pos);
      pos += 64;
    }
    if (pos < len) {
      st.buf.set(bytes.subarray(pos), 0);
      st.bufLen = len - pos;
    }
  }

  function sha256Hex(st) {
    const bitLo = (st.bytesLo << 3) >>> 0;
    const bitHi = ((st.bytesHi << 3) | (st.bytesLo >>> 29)) >>> 0;
    st.buf[st.bufLen] = 0x80;
    st.bufLen += 1;
    if (st.bufLen > 56) {
      st.buf.fill(0, st.bufLen, 64);
      sha256Compress(st, st.buf, 0);
      st.bufLen = 0;
    }
    st.buf.fill(0, st.bufLen, 56);
    const dv = new DataView(st.buf.buffer);
    dv.setUint32(56, bitHi, false);
    dv.setUint32(60, bitLo, false);
    sha256Compress(st, st.buf, 0);
    let out = "";
    for (let i = 0; i < 8; i += 1) {
      out += st.h[i].toString(16).padStart(8, "0");
    }
    return out;
  }

  function sha256HexBytes(bytes) {
    const st = sha256Create();
    sha256Update(st, bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes || 0));
    return sha256Hex(st);
  }

  const CRC32_TABLE = (() => {
    const tbl = new Uint32Array(256);
    for (let n = 0; n < 256; n += 1) {
      let c = n;
      for (let k = 0; k < 8; k += 1) {
        c = (c & 1) ? (0xedb88320 ^ (c >>> 1)) : (c >>> 1);
      }
      tbl[n] = c >>> 0;
    }
    return tbl;
  })();

  function crc32Update(crc, bytes) {
    let c = crc ^ 0xffffffff;
    for (let i = 0; i < bytes.length; i += 1) {
      c = CRC32_TABLE[(c ^ bytes[i]) & 0xff] ^ (c >>> 8);
    }
    return (c ^ 0xffffffff) >>> 0;
  }

  function isSafeZipEntryName(name) {
    if (!name || name.length > 260) return false;
    if (name.startsWith("/") || name.indexOf("\\") !== -1) return false;
    if (/[\x00-\x1f\x7f]/.test(name)) return false;
    const segs = name.split("/");
    for (let i = 0; i < segs.length; i += 1) {
      if (segs[i] === "..") return false;
    }
    return true;
  }

  function checkMediaMagic(name, head) {
    if (!head || head.length < 4) return false;
    const lower = String(name || "").toLowerCase();
    if (lower.endsWith(".png")) {
      return head[0] === 0x89 && head[1] === 0x50 && head[2] === 0x4e && head[3] === 0x47;
    }
    if (lower.endsWith(".wav")) {
      return head.length >= 12 &&
        head[0] === 0x52 && head[1] === 0x49 && head[2] === 0x46 && head[3] === 0x46 &&
        head[8] === 0x57 && head[9] === 0x41 && head[10] === 0x56 && head[11] === 0x45;
    }
    if (lower.endsWith(".ogg")) {
      return head[0] === 0x4f && head[1] === 0x67 && head[2] === 0x67 && head[3] === 0x53;
    }
    if (lower.endsWith(".mp4")) {
      return head.length >= 8 &&
        head[4] === 0x66 && head[5] === 0x74 && head[6] === 0x79 && head[7] === 0x70;
    }
    if (lower.endsWith(".mp3")) {
      const id3 = head[0] === 0x49 && head[1] === 0x44 && head[2] === 0x33;
      const sync = head[0] === 0xff && (head[1] & 0xe0) === 0xe0;
      return id3 || sync;
    }
    if (lower.endsWith(".zip") || lower.endsWith(".mcpack")) {
      return head[0] === 0x50 && head[1] === 0x4b && (head[2] === 0x03 || head[2] === 0x05);
    }
    return true;
  }

  async function verifyBackupZipFile(file) {
    const result = {
      ok: false,
      status: "error",
      summary: "",
      entryCount: 0,
      validJsonCount: 0,
      mediaOkCount: 0,
      warningsCount: 0,
      errorsCount: 0,
      missingExpected: EXPECTED_TAKEOUT_FILES.slice(),
      checksumStatus: "legacy_no_checksums",
      checksumsChecked: 0,
      checksumsMatched: 0,
      checksumsMismatched: 0,
      checksumsMissing: 0,
      checksumsUnlisted: 0,
    };

    if (!file || typeof file.slice !== "function" || !Number.isFinite(file.size) || file.size < 22) {
      result.errorsCount = 1;
      result.summary = "That file does not look like a valid ZIP backup.";
      return result;
    }
    if (file.size > BACKUP_MAX_FILE_BYTES) {
      result.errorsCount = 1;
      result.summary = "That ZIP is bigger than the 192 MiB browser safety limit.";
      return result;
    }

    const tailLen = Math.min(file.size, 65557);
    const tailBuf = await file.slice(file.size - tailLen, file.size).arrayBuffer();
    const tailView = new DataView(tailBuf);
    let eocdPos = -1;
    for (let i = tailLen - 22; i >= 0; i -= 1) {
      if (tailView.getUint32(i, true) === 0x06054b50) {
        const commentLen = tailView.getUint16(i + 20, true);
        if (i + 22 + commentLen === tailLen) {
          eocdPos = i;
          break;
        }
      }
    }
    if (eocdPos < 0) {
      result.errorsCount = 1;
      result.summary = "Could not find the ZIP directory header. The file may be incomplete or corrupted.";
      return result;
    }

    const totalEntries = tailView.getUint16(eocdPos + 10, true);
    const cdSize = tailView.getUint32(eocdPos + 12, true);
    const cdOffset = tailView.getUint32(eocdPos + 16, true);
    if (totalEntries === 0xffff || cdSize === 0xffffffff || cdOffset === 0xffffffff) {
      result.errorsCount = 1;
      result.summary = "Unsupported ZIP64 archive format.";
      return result;
    }
    if (totalEntries > BACKUP_MAX_ENTRIES) {
      result.errorsCount = 1;
      result.summary = "Archive has too many entries (safety limit is 256 files).";
      return result;
    }
    if (cdOffset + cdSize > file.size) {
      result.errorsCount = 1;
      result.summary = "ZIP directory points past the end of the file.";
      return result;
    }

    const cdBuf = await file.slice(cdOffset, cdOffset + cdSize).arrayBuffer();
    const cdBytes = new Uint8Array(cdBuf);
    const cdView = new DataView(cdBuf);
    const decoder = new TextDecoder("utf-8", { fatal: true });
    const entries = [];
    const seenNames = new Set();
    let offset = 0;

    for (let idx = 0; idx < totalEntries; idx += 1) {
      if (offset + 46 > cdBytes.length || cdView.getUint32(offset, true) !== 0x02014b50) {
        result.errorsCount += 1;
        result.summary = "ZIP directory entry is corrupted.";
        return result;
      }
      const method = cdView.getUint16(offset + 10, true);
      const expectedCrc = cdView.getUint32(offset + 16, true);
      const compSize = cdView.getUint32(offset + 20, true);
      const nameLen = cdView.getUint16(offset + 28, true);
      const extraLen = cdView.getUint16(offset + 30, true);
      const commentLen = cdView.getUint16(offset + 32, true);
      const extAttr = cdView.getUint32(offset + 38, true);
      const localOffset = cdView.getUint32(offset + 42, true);

      const nameEnd = offset + 46 + nameLen;
      if (nameEnd > cdBytes.length) {
        result.errorsCount += 1;
        result.summary = "ZIP entry name is truncated.";
        return result;
      }

      let name = "";
      try {
        name = decoder.decode(cdBytes.subarray(offset + 46, nameEnd));
      } catch (_err) {
        result.errorsCount += 1;
        result.summary = "ZIP contains an invalid non-UTF-8 entry name.";
        return result;
      }

      offset = nameEnd + extraLen + commentLen;

      if (!isSafeZipEntryName(name)) {
        result.errorsCount += 1;
        result.summary = "Rejected unsafe file path inside the ZIP archive.";
        return result;
      }
      if (seenNames.has(name)) {
        result.errorsCount += 1;
        result.summary = "Rejected duplicate file entries inside the ZIP archive.";
        return result;
      }
      seenNames.add(name);

      const unixMode = (extAttr >>> 16) & 0o170000;
      if (unixMode === 0o120000) {
        result.errorsCount += 1;
        result.summary = "Rejected symlink entry inside the ZIP archive.";
        return result;
      }

      if (name.endsWith("/")) continue;
      if (method !== 0 && method !== 8) {
        result.errorsCount += 1;
        result.summary = "Unsupported ZIP compression method inside archive.";
        return result;
      }

      entries.push({ name, method, expectedCrc, compSize, localOffset });
    }

    const foundExpected = new Set();
    const computedSha256 = new Map();
    let sumsText = null;
    let totalUncomp = 0;

    for (let i = 0; i < entries.length; i += 1) {
      const ent = entries[i];
      if (ent.localOffset + 30 > file.size) {
        result.errorsCount += 1;
        result.summary = "Truncated local file header inside ZIP.";
        return result;
      }
      const lfhBuf = await file.slice(ent.localOffset, ent.localOffset + 30).arrayBuffer();
      const lfhView = new DataView(lfhBuf);
      if (lfhView.getUint32(0, true) !== 0x04034b50) {
        result.errorsCount += 1;
        result.summary = "Corrupted local file header inside ZIP.";
        return result;
      }
      const lfhNameLen = lfhView.getUint16(26, true);
      const lfhExtraLen = lfhView.getUint16(28, true);
      const dataStart = ent.localOffset + 30 + lfhNameLen + lfhExtraLen;
      const dataEnd = dataStart + ent.compSize;
      if (dataEnd > file.size) {
        result.errorsCount += 1;
        result.summary = "File data inside ZIP is truncated.";
        return result;
      }

      const isSums = ent.name === "SHA256SUMS.txt";
      const isJson = EXPECTED_JSON_SET.has(ent.name) || ent.name.endsWith(".json");
      const isText = TEXT_EXT_RE.test(ent.name);
      const maxForEntry = isSums ? BACKUP_MAX_SUMS_BYTES : (isJson ? BACKUP_MAX_JSON_BYTES : BACKUP_MAX_ENTRY_BYTES);
      const slice = file.slice(dataStart, dataEnd);

      let stream;
      if (ent.method === 0) {
        stream = slice.stream();
      } else {
        if (typeof DecompressionStream !== "function") {
          result.errorsCount += 1;
          result.summary = "This browser does not support streaming ZIP decompression.";
          return result;
        }
        stream = slice.stream().pipeThrough(new DecompressionStream("deflate-raw"));
      }

      const reader = stream.getReader();
      let crc = 0;
      const shaState = isSums ? null : sha256Create();
      let entryBytes = 0;
      const headBytes = new Uint8Array(16);
      let headLen = 0;
      const collectChunks = (isJson || isSums) ? [] : null;

      try {
        while (true) {
          const step = await reader.read();
          if (step.done) break;
          const chunk = step.value;
          if (!chunk || !chunk.length) continue;
          entryBytes += chunk.length;
          totalUncomp += chunk.length;

          if (entryBytes > maxForEntry || totalUncomp > BACKUP_MAX_TOTAL_UNCOMP) {
            await reader.cancel();
            result.errorsCount += 1;
            result.summary = "Rejected oversized or zip-bomb entry exceeding safety cap.";
            return result;
          }
          if (ent.method === 8 && ent.compSize > 0) {
            const ratio = entryBytes / ent.compSize;
            const maxRatio = isText ? 100 : 20;
            if (entryBytes > 65536 && ratio > maxRatio) {
              await reader.cancel();
              result.errorsCount += 1;
              result.summary = "Rejected suspicious compression ratio inside ZIP.";
              return result;
            }
          }

          crc = crc32Update(crc, chunk);
          if (shaState) sha256Update(shaState, chunk);
          if (headLen < 16) {
            const take = Math.min(16 - headLen, chunk.length);
            headBytes.set(chunk.subarray(0, take), headLen);
            headLen += take;
          }
          if (collectChunks) {
            collectChunks.push(chunk);
          }
        }
      } catch (_err) {
        result.errorsCount += 1;
        result.summary = "Could not decompress an entry inside the ZIP (file may be damaged).";
        return result;
      }

      if (crc !== ent.expectedCrc) {
        result.errorsCount += 1;
        result.summary = "CRC checksum mismatch! One or more files inside this backup are corrupted.";
        return result;
      }

      result.entryCount += 1;
      if (shaState) {
        computedSha256.set(ent.name, sha256Hex(shaState));
      }
      if (EXPECTED_TAKEOUT_FILES.indexOf(ent.name) !== -1) {
        foundExpected.add(ent.name);
      }

      if (isSums && collectChunks) {
        const joined = new Uint8Array(entryBytes);
        let pos = 0;
        collectChunks.forEach((c) => {
          joined.set(c, pos);
          pos += c.length;
        });
        try {
          sumsText = new TextDecoder("utf-8", { fatal: true }).decode(joined);
        } catch (_err) {
          result.errorsCount += 1;
          result.checksumStatus = "mismatch";
        }
      } else if (isJson && collectChunks) {
        const joined = new Uint8Array(entryBytes);
        let pos = 0;
        collectChunks.forEach((c) => {
          joined.set(c, pos);
          pos += c.length;
        });
        try {
          JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(joined));
          result.validJsonCount += 1;
        } catch (_err) {
          result.errorsCount += 1;
        }
      } else if (ent.name.startsWith("vault/media/")) {
        if (checkMediaMagic(ent.name, headBytes.subarray(0, headLen))) {
          result.mediaOkCount += 1;
        } else {
          result.warningsCount += 1;
        }
      }
    }

    // R22-B: Two-pass reconciliation against SHA256SUMS.txt (written LAST by takeout.py)
    if (sumsText !== null) {
      const listedMap = new Map();
      let parseBad = 0;
      const rawLines = sumsText.split("\n");
      for (let i = 0; i < rawLines.length; i += 1) {
        const line = rawLines[i];
        if (!line) continue;
        const m = SHA256_LINE_RE.exec(line);
        if (!m) {
          parseBad += 1;
          continue;
        }
        const hex = m[1];
        const member = m[2];
        if (!isSafeZipEntryName(member) || member === "SHA256SUMS.txt" || listedMap.has(member)) {
          parseBad += 1;
          continue;
        }
        listedMap.set(member, hex);
      }

      result.checksumsChecked = listedMap.size;
      listedMap.forEach((expectedHex, member) => {
        if (!computedSha256.has(member)) {
          result.checksumsMissing += 1;
        } else if (computedSha256.get(member) === expectedHex) {
          result.checksumsMatched += 1;
        } else {
          result.checksumsMismatched += 1;
        }
      });
      computedSha256.forEach((_hex, member) => {
        if (!listedMap.has(member)) {
          result.checksumsUnlisted += 1;
        }
      });

      const totalIssues = parseBad + result.checksumsMismatched + result.checksumsMissing + result.checksumsUnlisted;
      if (totalIssues > 0 || listedMap.size === 0) {
        result.checksumStatus = "mismatch";
        result.errorsCount += Math.max(1, totalIssues);
      } else {
        result.checksumStatus = "verified";
      }
    } else if (result.checksumStatus !== "mismatch") {
      result.checksumStatus = "legacy_no_checksums";
    }

    result.missingExpected = EXPECTED_TAKEOUT_FILES.filter((f) => !foundExpected.has(f));
    if (result.missingExpected.length > 0) {
      result.warningsCount += result.missingExpected.length;
    }

    if (result.errorsCount > 0) {
      result.ok = false;
      result.status = "error";
      result.summary = result.checksumStatus === "mismatch"
        ? "Internal consistency / bitrot check found a SHA-256 checksum mismatch or missing/unlisted file."
        : ("Backup check found " + result.errorsCount + " problem(s). Try downloading a fresh backup ZIP.");
    } else if (result.warningsCount > 0) {
      result.ok = true;
      result.status = "warn";
      result.summary = "ZIP files are intact, with " + result.warningsCount + " note(s) to check.";
    } else if (result.checksumStatus === "legacy_no_checksums") {
      result.ok = true;
      result.status = "ok";
      result.summary = "Legacy backup verified (all CRC checks passed; created before SHA256SUMS.txt).";
    } else {
      result.ok = true;
      result.status = "ok";
      result.summary = "All good! Internal consistency / bitrot check verified every SHA-256 checksum cleanly!";
    }
    return result;
  }

  function renderBackupVerifyReport(report) {
    const box = document.getElementById("backupVerifyReport");
    if (!box) return;
    box.classList.remove("hidden");
    box.textContent = "";

    const head = document.createElement("div");
    head.className = "card-head-row";
    const badge = document.createElement("span");
    badge.className = "status-pill " + (
      report.status === "ok" ? "status-teal" : (report.status === "warn" ? "status-amber" : "status-blush")
    );
    badge.textContent = report.status === "ok" ? "Backup Verified!" : (report.status === "warn" ? "Verified With Notes" : "Backup Problem");
    head.appendChild(badge);

    const shaBadge = document.createElement("span");
    if (report.checksumStatus === "verified") {
      shaBadge.className = "status-pill status-teal";
      shaBadge.textContent = "Bitrot check: All checksums verified (" + report.checksumsMatched + "/" + report.checksumsChecked + ")";
    } else if (report.checksumStatus === "mismatch") {
      shaBadge.className = "status-pill status-blush";
      shaBadge.textContent = "Bitrot check: Checksum mismatch";
    } else {
      shaBadge.className = "status-pill status-amber";
      shaBadge.textContent = "Bitrot check: Legacy backup (no SHA256SUMS.txt)";
    }
    head.appendChild(shaBadge);
    box.appendChild(head);

    const summary = document.createElement("p");
    summary.className = "muted-copy";
    summary.textContent = report.summary || "";
    box.appendChild(summary);

    const stats = document.createElement("div");
    stats.className = "backup-verify-stats";
    const statItems = [
      "Files checked: " + report.entryCount,
      "Data files valid: " + report.validJsonCount,
      "Media verified: " + report.mediaOkCount,
      "Warnings: " + report.warningsCount,
      "Errors: " + report.errorsCount,
    ];
    if (report.checksumStatus === "mismatch") {
      statItems.push(
        "SHA mismatched: " + report.checksumsMismatched,
        "Missing: " + report.checksumsMissing,
        "Unlisted: " + report.checksumsUnlisted
      );
    }
    statItems.forEach((label) => {
      const pill = document.createElement("span");
      pill.className = "status-pill status-purple";
      pill.textContent = label;
      stats.appendChild(pill);
    });
    box.appendChild(stats);

    if (Array.isArray(report.missingExpected) && report.missingExpected.length) {
      const miss = document.createElement("p");
      miss.className = "helper-note";
      miss.textContent = "Missing expected backup items: " + report.missingExpected.join(", ");
      box.appendChild(miss);
    }
  }

  /* ========================
     R24-D: 100% LOCAL ZERO-UPLOAD MINECRAFT PACK (.mcpack / .zip) PRE-FLIGHT INSPECTOR
     ======================== */
  const PACK_MAX_FILE_BYTES = 64 * 1024 * 1024;
  const PACK_MAX_ENTRIES = 256;
  const PACK_MAX_TOTAL_UNCOMP = 64 * 1024 * 1024;
  const PACK_MAX_JSON_BYTES = 256 * 1024;
  const PACK_MAX_ICON_BYTES = 2 * 1024 * 1024;
  const PACK_MAX_ICON_DIM = 1024;
  const PACK_MAX_OTHER_ENTRY_BYTES = 32 * 1024 * 1024;
  const PACK_OGG_HEAD_BYTES = 64;
  const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

  // R25-D: Closed static allowlisted fix-tip templates (zero untrusted filename/manifest/URL interpolation!)
  const PACK_FIX_TEMPLATES = Object.freeze({
    ok: "Next step: Ready to import into Minecraft! Open this .mcpack for Bedrock or drop this .zip into your Java resourcepacks folder.",
    nested_root: "Fix: Re-zip the files inside the folder so manifest.json or pack.mcmeta sits at the top level of the ZIP.",
    missing_manifest: "Fix: Add a valid manifest.json (Bedrock) or pack.mcmeta (Java) at the top level of the pack.",
    bad_json: "Fix: Repair the JSON syntax in manifest.json, pack.mcmeta, or sounds config and re-zip the pack.",
    bad_manifest_fields: "Fix: Check that format_version, pack_format, and all Bedrock header and module UUIDs are valid.",
    icon_oversized: "Fix: Resize pack_icon.png or pack.png to 256x256 (max 1024x1024 and under 2 MiB) using the Pack Icon Cropper.",
    icon_not_square: "Tip: Crop your pack icon to a square 256x256 PNG so it looks crisp inside Minecraft.",
    icon_missing: "Tip: Add a 256x256 pack_icon.png (Bedrock) or pack.png (Java) if you want custom cover art in Minecraft.",
    bad_ogg: "Fix: Re-export your audio tracks as valid Ogg Vorbis (.ogg) files from AUX Vault before packing.",
    unsafe_path: "Fix: Remove unsafe paths, parent folders (..), symlinks, or duplicate filenames and rebuild the pack.",
    size_limit: "Fix: Keep the pack under the 64 MiB decompressed safety cap and metadata JSON under 256 KiB.",
    corrupt_zip: "Fix: Re-download or re-export the pack because the ZIP archive or CRC checksum is damaged.",
  });

  function resolvePackFixTips(keys, isOk) {
    const outKeys = [];
    const warningOnlyKeys = { icon_missing: true, icon_not_square: true };
    if (isOk) {
      outKeys.push("ok");
    }
    if (Array.isArray(keys)) {
      keys.forEach((k) => {
        if (Object.prototype.hasOwnProperty.call(PACK_FIX_TEMPLATES, k) && !warningOnlyKeys[k] && outKeys.indexOf(k) === -1) {
          outKeys.push(k);
        }
      });
      keys.forEach((k) => {
        if (Object.prototype.hasOwnProperty.call(PACK_FIX_TEMPLATES, k) && warningOnlyKeys[k] && outKeys.indexOf(k) === -1) {
          outKeys.push(k);
        }
      });
    }
    if (!outKeys.length) {
      outKeys.push(isOk ? "ok" : "corrupt_zip");
    }
    return {
      fixTipKey: outKeys[0],
      fixTips: outKeys.slice(0, 3).map((k) => PACK_FIX_TEMPLATES[k]),
    };
  }

  function scrubPackText(raw, maxLen) {
    const s = String(raw == null ? "" : raw)
      .replace(/[\u0000-\u001f\u007f]+/g, " ")
      .replace(/[\u2014\u2013]/g, "-")
      .replace(/\s+/g, " ")
      .trim();
    const cap = maxLen || 120;
    return s.length > cap ? (s.slice(0, cap - 3).trimEnd() + "...") : s;
  }

  function parsePngIhdr(bytes) {
    if (!bytes || bytes.length < 24) {
      return { ok: false, error: "Icon PNG is truncated (missing IHDR header)." };
    }
    const sig = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a];
    for (let i = 0; i < 8; i += 1) {
      if (bytes[i] !== sig[i]) {
        return { ok: false, error: "Icon file does not start with valid PNG magic bytes." };
      }
    }
    const ihdrLen = ((bytes[8] << 24) | (bytes[9] << 16) | (bytes[10] << 8) | bytes[11]) >>> 0;
    const isIhdr = bytes[12] === 0x49 && bytes[13] === 0x48 && bytes[14] === 0x44 && bytes[15] === 0x52;
    if (ihdrLen !== 13 || !isIhdr) {
      return { ok: false, error: "Icon PNG is missing a valid IHDR chunk." };
    }
    const width = ((bytes[16] << 24) | (bytes[17] << 16) | (bytes[18] << 8) | bytes[19]) >>> 0;
    const height = ((bytes[20] << 24) | (bytes[21] << 16) | (bytes[22] << 8) | bytes[23]) >>> 0;
    if (width < 1 || height < 1 || width > PACK_MAX_ICON_DIM || height > PACK_MAX_ICON_DIM) {
      return {
        ok: false,
        width,
        height,
        error: "Icon dimensions (" + width + "x" + height + ") exceed the safe 1..1024 px limit.",
      };
    }
    return { ok: true, width, height, square: width === height };
  }

  async function parseZipDirectory(file, maxFileBytes, maxEntries, label) {
    if (!file || typeof file.slice !== "function" || !Number.isFinite(file.size) || file.size < 22) {
      return { ok: false, error: "That file does not look like a valid ZIP archive." };
    }
    if (file.size > maxFileBytes) {
      const mib = Math.round(maxFileBytes / (1024 * 1024));
      return { ok: false, error: "That " + (label || "ZIP") + " is bigger than the " + mib + " MiB browser safety limit." };
    }

    const tailLen = Math.min(file.size, 65557);
    const tailBuf = await file.slice(file.size - tailLen, file.size).arrayBuffer();
    const tailView = new DataView(tailBuf);
    let eocdPos = -1;
    for (let i = tailLen - 22; i >= 0; i -= 1) {
      if (tailView.getUint32(i, true) === 0x06054b50) {
        const commentLen = tailView.getUint16(i + 20, true);
        if (i + 22 + commentLen === tailLen) {
          eocdPos = i;
          break;
        }
      }
    }
    if (eocdPos < 0) {
      return { ok: false, error: "Could not find the ZIP directory header. The file may be incomplete or corrupted." };
    }

    const totalEntries = tailView.getUint16(eocdPos + 10, true);
    const cdSize = tailView.getUint32(eocdPos + 12, true);
    const cdOffset = tailView.getUint32(eocdPos + 16, true);
    if (totalEntries === 0xffff || cdSize === 0xffffffff || cdOffset === 0xffffffff) {
      return { ok: false, error: "Unsupported ZIP64 archive format." };
    }
    if (totalEntries > maxEntries) {
      return { ok: false, error: "Archive has too many entries (safety limit is " + maxEntries + " files)." };
    }
    if (cdOffset + cdSize > file.size) {
      return { ok: false, error: "ZIP directory points past the end of the file." };
    }

    const cdBuf = await file.slice(cdOffset, cdOffset + cdSize).arrayBuffer();
    const cdBytes = new Uint8Array(cdBuf);
    const cdView = new DataView(cdBuf);
    const decoder = new TextDecoder("utf-8", { fatal: true });
    const entries = [];
    const seenNames = new Set();
    let offset = 0;

    for (let idx = 0; idx < totalEntries; idx += 1) {
      if (offset + 46 > cdBytes.length || cdView.getUint32(offset, true) !== 0x02014b50) {
        return { ok: false, error: "ZIP directory entry is corrupted." };
      }
      const method = cdView.getUint16(offset + 10, true);
      const expectedCrc = cdView.getUint32(offset + 16, true);
      const compSize = cdView.getUint32(offset + 20, true);
      const nameLen = cdView.getUint16(offset + 28, true);
      const extraLen = cdView.getUint16(offset + 30, true);
      const commentLen = cdView.getUint16(offset + 32, true);
      const extAttr = cdView.getUint32(offset + 38, true);
      const localOffset = cdView.getUint32(offset + 42, true);

      const nameEnd = offset + 46 + nameLen;
      if (nameEnd > cdBytes.length) {
        return { ok: false, error: "ZIP entry name is truncated." };
      }

      let name = "";
      try {
        name = decoder.decode(cdBytes.subarray(offset + 46, nameEnd));
      } catch (_err) {
        return { ok: false, error: "ZIP contains an invalid non-UTF-8 entry name." };
      }

      offset = nameEnd + extraLen + commentLen;

      if (!isSafeZipEntryName(name)) {
        return { ok: false, error: "Rejected unsafe file path inside the ZIP archive." };
      }
      if (seenNames.has(name)) {
        return { ok: false, error: "Rejected duplicate file entries inside the ZIP archive." };
      }
      seenNames.add(name);

      const unixMode = (extAttr >>> 16) & 0o170000;
      if (unixMode === 0o120000) {
        return { ok: false, error: "Rejected symlink entry inside the ZIP archive." };
      }

      if (name.endsWith("/")) continue;
      if (method !== 0 && method !== 8) {
        return { ok: false, error: "Unsupported ZIP compression method inside archive." };
      }

      entries.push({ name, method, expectedCrc, compSize, localOffset });
    }
    return { ok: true, entries };
  }

  async function inspectMinecraftPackFile(file) {
    const report = {
      ok: false,
      status: "error",
      edition: "unknown",
      editionLabel: "Unknown Pack",
      packName: "",
      packDescription: "",
      formatLabel: "",
      uuidOk: null,
      iconStatus: "none",
      iconWidth: 0,
      iconHeight: 0,
      entryCount: 0,
      oggOkCount: 0,
      oggBadCount: 0,
      jsonCheckedCount: 0,
      totalUncompBytes: 0,
      errorsCount: 0,
      warningsCount: 0,
      issues: [],
      notes: [],
      fixTipKey: "",
      fixTips: [],
      summary: "",
    };
    const tipKeys = [];
    function addTipKey(k) {
      if (Object.prototype.hasOwnProperty.call(PACK_FIX_TEMPLATES, k) && tipKeys.indexOf(k) === -1) {
        tipKeys.push(k);
      }
    }
    function finalizeTips() {
      const resolved = resolvePackFixTips(tipKeys, report.ok);
      report.fixTipKey = resolved.fixTipKey;
      report.fixTips = resolved.fixTips;
      return report;
    }

    const dir = await parseZipDirectory(file, PACK_MAX_FILE_BYTES, PACK_MAX_ENTRIES, "pack");
    if (!dir.ok) {
      report.errorsCount = 1;
      report.issues.push(dir.error);
      report.summary = dir.error;
      const errLow = String(dir.error || "").toLowerCase();
      if (errLow.indexOf("unsafe") !== -1 || errLow.indexOf("duplicate") !== -1 || errLow.indexOf("symlink") !== -1) {
        addTipKey("unsafe_path");
      } else if (errLow.indexOf("bigger") !== -1 || errLow.indexOf("too many") !== -1) {
        addTipKey("size_limit");
      } else {
        addTipKey("corrupt_zip");
      }
      return finalizeTips();
    }

    const entries = dir.entries;
    const entryNames = new Set(entries.map((e) => e.name));
    const hasBedrockRoot = entryNames.has("manifest.json");
    const hasJavaRoot = entryNames.has("pack.mcmeta");

    if (hasBedrockRoot && !hasJavaRoot) {
      report.edition = "bedrock";
      report.editionLabel = "Bedrock (.mcpack)";
    } else if (hasJavaRoot && !hasBedrockRoot) {
      report.edition = "java";
      report.editionLabel = "Java (.zip)";
    } else if (hasBedrockRoot && hasJavaRoot) {
      report.edition = "hybrid";
      report.editionLabel = "Java + Bedrock";
      report.warningsCount += 1;
      report.notes.push("Pack contains both manifest.json and pack.mcmeta.");
    } else {
      const hasNested = entries.some((e) => /(?:^|\/)(?:manifest\.json|pack\.mcmeta)$/.test(e.name));
      report.errorsCount += 1;
      if (hasNested) {
        addTipKey("nested_root");
        report.issues.push("manifest.json or pack.mcmeta is inside a subfolder! Minecraft needs it at the top level of the ZIP.");
      } else {
        addTipKey("missing_manifest");
        report.issues.push("Missing manifest.json (Bedrock) or pack.mcmeta (Java) at the top level of the pack.");
      }
    }

    const JSON_TARGET_NAMES = new Set([
      "manifest.json",
      "pack.mcmeta",
      "sounds/sound_definitions.json",
      "assets/minecraft/sounds.json",
    ]);
    const ICON_TARGET_NAMES = new Set(["pack_icon.png", "pack.png"]);
    const parsedJsons = {};
    let totalUncomp = 0;

    for (let i = 0; i < entries.length; i += 1) {
      const ent = entries[i];
      if (ent.localOffset + 30 > file.size) {
        report.errorsCount += 1;
        addTipKey("corrupt_zip");
        report.issues.push("Truncated local file header inside pack.");
        report.summary = "Pack archive is damaged (truncated local header).";
        return finalizeTips();
      }
      const lfhBuf = await file.slice(ent.localOffset, ent.localOffset + 30).arrayBuffer();
      const lfhView = new DataView(lfhBuf);
      if (lfhView.getUint32(0, true) !== 0x04034b50) {
        report.errorsCount += 1;
        addTipKey("corrupt_zip");
        report.issues.push("Corrupted local file header inside pack.");
        report.summary = "Pack archive is damaged (corrupted local header).";
        return finalizeTips();
      }
      const lfhNameLen = lfhView.getUint16(26, true);
      const lfhExtraLen = lfhView.getUint16(28, true);
      const dataStart = ent.localOffset + 30 + lfhNameLen + lfhExtraLen;
      const dataEnd = dataStart + ent.compSize;
      if (dataEnd > file.size) {
        report.errorsCount += 1;
        addTipKey("corrupt_zip");
        report.issues.push("Pack file data is truncated.");
        report.summary = "Pack archive is truncated.";
        return finalizeTips();
      }

      const lower = ent.name.toLowerCase();
      const isTargetJson = JSON_TARGET_NAMES.has(ent.name);
      const isTargetIcon = ICON_TARGET_NAMES.has(ent.name);
      const isOgg = lower.endsWith(".ogg");
      const isText = isTargetJson || TEXT_EXT_RE.test(ent.name) || lower.endsWith(".mcmeta");
      const maxForEntry = isTargetJson
        ? PACK_MAX_JSON_BYTES
        : (isTargetIcon ? PACK_MAX_ICON_BYTES : PACK_MAX_OTHER_ENTRY_BYTES);

      const slice = file.slice(dataStart, dataEnd);
      let stream;
      if (ent.method === 0) {
        stream = slice.stream();
      } else {
        if (typeof DecompressionStream !== "function") {
          report.errorsCount += 1;
          report.issues.push("This browser does not support streaming ZIP decompression.");
          report.summary = "Browser cannot decompress ZIP entries.";
          return report;
        }
        stream = slice.stream().pipeThrough(new DecompressionStream("deflate-raw"));
      }

      const reader = stream.getReader();
      let crc = 0;
      let entryBytes = 0;
      const headCap = isOgg ? PACK_OGG_HEAD_BYTES : 24;
      const headBytes = new Uint8Array(headCap);
      let headLen = 0;
      const collectChunks = isTargetJson ? [] : null;

      try {
        while (true) {
          const step = await reader.read();
          if (step.done) break;
          const chunk = step.value;
          if (!chunk || !chunk.length) continue;
          entryBytes += chunk.length;
          totalUncomp += chunk.length;

          if (entryBytes > maxForEntry || totalUncomp > PACK_MAX_TOTAL_UNCOMP) {
            await reader.cancel();
            report.errorsCount += 1;
            addTipKey(isTargetIcon ? "icon_oversized" : "size_limit");
            const reason = isTargetJson
              ? "Pack metadata JSON exceeds the 256 KiB safety cap."
              : (isTargetIcon
                ? "Pack icon PNG exceeds the 2 MiB safety cap."
                : "Rejected oversized or zip-bomb entry exceeding the 64 MiB pack safety cap.");
            report.issues.push(reason);
            report.summary = reason;
            return finalizeTips();
          }

          if (ent.method === 8 && ent.compSize > 0) {
            const ratio = entryBytes / ent.compSize;
            const maxRatio = isText ? 100 : 20;
            if (entryBytes > 65536 && ratio > maxRatio) {
              await reader.cancel();
              report.errorsCount += 1;
              addTipKey("size_limit");
              report.issues.push("Rejected suspicious compression ratio inside pack.");
              report.summary = "Rejected suspicious compression ratio (zip-bomb guard).";
              return finalizeTips();
            }
          }

          crc = crc32Update(crc, chunk);
          if (headLen < headCap) {
            const take = Math.min(headCap - headLen, chunk.length);
            headBytes.set(chunk.subarray(0, take), headLen);
            headLen += take;
          }
          if (collectChunks) {
            collectChunks.push(chunk);
          }
        }
      } catch (_err) {
        report.errorsCount += 1;
        addTipKey("corrupt_zip");
        report.issues.push("Could not decompress an entry inside this pack (file may be damaged).");
        report.summary = "Pack archive could not be decompressed cleanly.";
        return finalizeTips();
      }

      if (crc !== ent.expectedCrc) {
        report.errorsCount += 1;
        addTipKey("corrupt_zip");
        report.issues.push("CRC checksum mismatch on " + scrubPackText(ent.name, 64) + ".");
        report.summary = "Pack CRC checksum mismatch! Re-download the pack before importing.";
        return finalizeTips();
      }

      report.entryCount += 1;
      report.totalUncompBytes = totalUncomp;

      if (isTargetJson && collectChunks) {
        const joined = new Uint8Array(entryBytes);
        let pos = 0;
        collectChunks.forEach((c) => {
          joined.set(c, pos);
          pos += c.length;
        });
        try {
          parsedJsons[ent.name] = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(joined));
          report.jsonCheckedCount += 1;
        } catch (_err) {
          report.errorsCount += 1;
          addTipKey("bad_json");
          report.issues.push(scrubPackText(ent.name, 48) + " is not valid UTF-8 JSON.");
        }
      } else if (isTargetIcon) {
        const ihdr = parsePngIhdr(headBytes.subarray(0, headLen));
        if (!ihdr.ok) {
          report.errorsCount += 1;
          addTipKey("icon_oversized");
          report.iconStatus = "bad";
          report.iconWidth = ihdr.width || 0;
          report.iconHeight = ihdr.height || 0;
          report.issues.push(ihdr.error);
        } else {
          report.iconStatus = "ok";
          report.iconWidth = ihdr.width;
          report.iconHeight = ihdr.height;
          if (!ihdr.square) {
            report.warningsCount += 1;
            addTipKey("icon_not_square");
            report.notes.push("Pack icon is " + ihdr.width + "x" + ihdr.height + " (Minecraft prefers square icons like 256x256).");
          }
        }
      } else if (isOgg) {
        const validOgg = headLen >= 4 &&
          headBytes[0] === 0x4f &&
          headBytes[1] === 0x67 &&
          headBytes[2] === 0x67 &&
          headBytes[3] === 0x53;
        if (validOgg) {
          report.oggOkCount += 1;
        } else {
          report.oggBadCount += 1;
          report.errorsCount += 1;
          addTipKey("bad_ogg");
          report.issues.push("Audio file " + scrubPackText(ent.name, 64) + " is not a valid Ogg Vorbis (.ogg) stream.");
        }
      }
    }

    // Validate Bedrock manifest.json structure
    if (Object.prototype.hasOwnProperty.call(parsedJsons, "manifest.json")) {
      const m = parsedJsons["manifest.json"];
      const hdr = m && typeof m === "object" && m.header && typeof m.header === "object" ? m.header : null;
      const mods = m && typeof m === "object" && Array.isArray(m.modules) ? m.modules : null;
      const fv = m && typeof m.format_version === "number" ? m.format_version : null;

      if (fv !== 1 && fv !== 2) {
        report.errorsCount += 1;
        report.issues.push("Bedrock manifest.json has an unexpected format_version.");
      } else {
        report.formatLabel = "Bedrock format v" + fv;
      }

      if (!hdr) {
        report.errorsCount += 1;
        report.issues.push("Bedrock manifest.json is missing its header object.");
      } else {
        report.packName = scrubPackText(hdr.name || "", 100);
        report.packDescription = scrubPackText(hdr.description || "", 120);
        const hdrUuidOk = typeof hdr.uuid === "string" && UUID_RE.test(hdr.uuid.trim());
        const verOk = Array.isArray(hdr.version) && hdr.version.length === 3 && hdr.version.every((n) => Number.isInteger(n) && n >= 0);
        if (!hdrUuidOk) {
          report.errorsCount += 1;
          report.issues.push("Bedrock manifest.json header.uuid is missing or not a valid UUID.");
        }
        if (!verOk) {
          report.warningsCount += 1;
          report.notes.push("Bedrock header.version should be 3 numbers like [1, 0, 0].");
        }
        let modsUuidOk = true;
        if (!mods || mods.length === 0) {
          modsUuidOk = false;
          report.errorsCount += 1;
          report.issues.push("Bedrock manifest.json needs at least 1 module entry.");
        } else {
          mods.forEach((mod) => {
            if (!mod || typeof mod.uuid !== "string" || !UUID_RE.test(mod.uuid.trim())) {
              modsUuidOk = false;
            }
          });
          if (!modsUuidOk) {
            report.errorsCount += 1;
            report.issues.push("A module inside Bedrock manifest.json has an invalid UUID.");
          }
        }
        report.uuidOk = Boolean(hdrUuidOk && modsUuidOk);
      }

      if (Object.prototype.hasOwnProperty.call(parsedJsons, "sounds/sound_definitions.json")) {
        const sd = parsedJsons["sounds/sound_definitions.json"];
        if (!sd || typeof sd !== "object" || Array.isArray(sd)) {
          report.errorsCount += 1;
          report.issues.push("sounds/sound_definitions.json must be a JSON object.");
        }
      }
    }

    // Validate Java pack.mcmeta structure
    if (Object.prototype.hasOwnProperty.call(parsedJsons, "pack.mcmeta")) {
      const mc = parsedJsons["pack.mcmeta"];
      const packObj = mc && typeof mc === "object" && mc.pack && typeof mc.pack === "object" ? mc.pack : null;
      if (!packObj) {
        report.errorsCount += 1;
        report.issues.push("Java pack.mcmeta is missing its pack object.");
      } else {
        const pf = packObj.pack_format;
        const pfOk = Number.isInteger(pf) && pf >= 1 && pf <= 999;
        if (!pfOk) {
          report.errorsCount += 1;
          report.issues.push("Java pack.mcmeta pack_format must be a positive integer.");
        } else {
          report.formatLabel = report.formatLabel
            ? (report.formatLabel + " / Java pack_format " + pf)
            : ("Java pack_format " + pf);
        }
        const desc = typeof packObj.description === "string"
          ? packObj.description
          : (packObj.description && typeof packObj.description.text === "string" ? packObj.description.text : "");
        if (!report.packDescription) {
          report.packDescription = scrubPackText(desc, 120);
        }
      }

      if (Object.prototype.hasOwnProperty.call(parsedJsons, "assets/minecraft/sounds.json")) {
        const sj = parsedJsons["assets/minecraft/sounds.json"];
        if (!sj || typeof sj !== "object" || Array.isArray(sj)) {
          report.errorsCount += 1;
          report.issues.push("assets/minecraft/sounds.json must be a JSON object.");
        }
      }
    }

    if (report.iconStatus === "none") {
      report.warningsCount += 1;
      addTipKey("icon_missing");
      report.notes.push("No pack icon PNG found (Minecraft will show its default icon).");
    }

    if (report.errorsCount > 0 && !tipKeys.some((k) => k !== "icon_missing" && k !== "icon_not_square")) {
      addTipKey("bad_manifest_fields");
    }

    if (report.errorsCount > 0) {
      report.ok = false;
      report.status = "error";
      report.summary = "Pack check found " + report.errorsCount + " problem(s) to fix before importing to Minecraft.";
    } else if (report.warningsCount > 0) {
      report.ok = true;
      report.status = "warn";
      report.summary = report.editionLabel + " looks valid with " + report.warningsCount + " note(s).";
    } else {
      report.ok = true;
      report.status = "ok";
      report.summary = "All good! This " + report.editionLabel + " pack passed every safety and Minecraft format check!";
    }
    return finalizeTips();
  }

  function renderPackPreflightReport(report) {
    const box = document.getElementById("packPreflightReport");
    if (!box) return;
    box.classList.remove("hidden");
    box.textContent = "";

    const head = document.createElement("div");
    head.className = "card-head-row";
    const badge = document.createElement("span");
    badge.className = "status-pill " + (
      report.status === "ok" ? "status-teal" : (report.status === "warn" ? "status-amber" : "status-blush")
    );
    badge.textContent = report.status === "ok"
      ? "Pack Ready!"
      : (report.status === "warn" ? "Pack Ready With Notes" : "Pack Problem");
    head.appendChild(badge);

    const edPill = document.createElement("span");
    edPill.className = "status-pill status-purple";
    edPill.textContent = report.editionLabel || "Unknown Pack";
    head.appendChild(edPill);
    box.appendChild(head);

    const summary = document.createElement("p");
    summary.className = "muted-copy";
    summary.textContent = report.summary || "";
    box.appendChild(summary);

    if (report.packName || report.packDescription) {
      const metaP = document.createElement("p");
      metaP.className = "helper-note";
      metaP.textContent = [report.packName, report.packDescription].filter(Boolean).join(" | ");
      box.appendChild(metaP);
    }

    const iconText = report.iconStatus === "ok"
      ? (report.iconWidth + "x" + report.iconHeight + " PNG OK")
      : (report.iconStatus === "bad" ? "Icon PNG invalid" : "No custom icon");

    const stats = document.createElement("div");
    stats.className = "backup-verify-stats";
    const chips = [
      "Files checked: " + report.entryCount,
      "Icon: " + iconText,
      "Ogg audio OK: " + report.oggOkCount,
      "Errors: " + report.errorsCount,
      "Warnings: " + report.warningsCount,
    ];
    if (report.formatLabel) chips.push(report.formatLabel);
    if (report.uuidOk !== null) chips.push("UUIDs: " + (report.uuidOk ? "Valid" : "Invalid"));
    if (report.oggBadCount > 0) chips.push("Bad .ogg: " + report.oggBadCount);

    chips.forEach((txt) => {
      const span = document.createElement("span");
      span.className = "backup-stat-chip";
      span.textContent = txt;
      stats.appendChild(span);
    });
    box.appendChild(stats);

    if (Array.isArray(report.fixTips) && report.fixTips.length > 0) {
      const tipBox = document.createElement("div");
      tipBox.className = "pack-fix-tip-box " + (report.ok ? "is-ok" : "is-fix");
      tipBox.setAttribute("data-pack-fix-key", report.fixTipKey || "");
      report.fixTips.forEach((tipText) => {
        const tp = document.createElement("p");
        tp.className = "pack-fix-tip-line";
        tp.textContent = tipText;
        tipBox.appendChild(tp);
      });
      box.appendChild(tipBox);
    }

    if (Array.isArray(report.issues) && report.issues.length > 0) {
      const ul = document.createElement("ul");
      ul.className = "pack-preflight-list";
      report.issues.slice(0, 6).forEach((msg) => {
        const li = document.createElement("li");
        li.className = "pack-issue-item";
        li.textContent = msg;
        ul.appendChild(li);
      });
      box.appendChild(ul);
    }

    if (Array.isArray(report.notes) && report.notes.length > 0) {
      const noteEl = document.createElement("p");
      noteEl.className = "helper-note";
      noteEl.textContent = "Notes: " + report.notes.slice(0, 4).join(" | ");
      box.appendChild(noteEl);
    }
  }

  /* ========================
     ASK ADMIN DRAWER (TICKETS)
     ======================== */
  async function loadTickets() {
    const res = await App.api("/api/aux/tickets");
    if (!res.ok || !res.data) return;
    const items = Array.isArray(res.data.items) ? res.data.items : [];
    const list = document.getElementById("ticketsList");
    if (!list) return;
    if (!items.length) {
      list.innerHTML = '<p class="helper-note">No requests sent to Parent / Admin yet.</p>';
      return;
    }
    list.innerHTML = items.map((t) =>
      '<div class="list-row">' +
      '<div><strong>' + App.esc(t.title || "Request") + '</strong><p class="helper-note">' + App.esc(t.description || "") + "</p></div>" +
      '<span class="status-pill status-amber">' + App.esc(t.status || "open") + "</span>" +
      "</div>"
    ).join("");
  }

  function renderTicketConfirm() {
    const box = document.getElementById("ticketConfirmBox");
    if (!box) return;
    const intent = worldState.pendingTicketIntent;
    if (!intent) {
      box.classList.add("hidden");
      box.innerHTML = "";
      return;
    }
    box.classList.remove("hidden");
    box.innerHTML =
      '<p class="muted-copy"><strong>Ready to send to Parent / Admin?</strong> ' + App.esc(intent.summary || "") + "</p>" +
      '<div class="form-actions-row">' +
      '<button type="button" id="confirmTicketBtn" class="btn btn-amber btn-sm">Yes, Send to Parent / Admin!</button>' +
      '<button type="button" id="cancelTicketBtn" class="btn btn-ghost btn-sm">Cancel</button>' +
      "</div>";
  }

  async function startTicketIntent(e) {
    e.preventDefault();
    const titleEl = document.getElementById("ticketTitleInput");
    const descEl = document.getElementById("ticketDescInput");
    const title = String((titleEl && titleEl.value) || "").trim();
    const description = String((descEl && descEl.value) || "").trim();
    if (!title) {
      App.toast("Add a short title for Parent / Admin first!", "warn");
      return;
    }
    const res = await App.api("/api/aux/tickets/intents", {
      method: "POST",
      body: { title, description: description || title },
    });
    if (res.ok && res.data && res.data.intent_id) {
      worldState.pendingTicketIntent = res.data;
      renderTicketConfirm();
    } else {
      App.toast("Could not prepare that request right now.", "error");
    }
  }

  async function confirmTicketIntent() {
    const intent = worldState.pendingTicketIntent;
    if (!intent) return;
    const res = await App.api("/api/aux/tickets/confirm", {
      method: "POST",
      body: {
        intent_id: intent.intent_id,
        confirmation_token: intent.confirmation_token,
      },
    });
    worldState.pendingTicketIntent = null;
    renderTicketConfirm();
    if (res.ok) {
      const titleEl = document.getElementById("ticketTitleInput");
      const descEl = document.getElementById("ticketDescInput");
      if (titleEl) titleEl.value = "";
      if (descEl) descEl.value = "";
      App.toast((res.data && res.data.message) || "Sent to Parent / Admin!", "success");
      loadTickets();
    } else {
      App.toast("Could not send that request right now.", "error");
    }
  }

  /* ========================
     5-LAYER MEMORY BRAIN
     ======================== */
  async function loadMemory() {
    const res = await App.api("/api/aux/memory");
    if (!res.ok || !res.data) return;

    const layers = Array.isArray(res.data.layers) ? res.data.layers : [];
    const items = Array.isArray(res.data.items) ? res.data.items : [];
    worldState.layerMeta = layers;
    worldState.memoryItems = items;
    App.state.memoryLayers = layers;

    const statusPill = document.getElementById("brainStatusPill");
    if (statusPill) {
      statusPill.textContent = items.length + (items.length === 1 ? " memory" : " memories");
    }

    renderLayerPills();
    renderMemoryList();
  }

  function countForLayer(layerId) {
    const meta = worldState.layerMeta.find((l) => l.id === layerId);
    if (meta && typeof meta.count === "number") return meta.count;
    return worldState.memoryItems.filter((m) => m.layer === layerId).length;
  }

  function renderLayerPills() {
    const wrap = document.getElementById("brainLayerPills");
    if (!wrap) return;

    const total = worldState.memoryItems.length;
    const allPill =
      '<button type="button" class="layer-pill' + (worldState.activeLayer === "all" ? " is-active" : "") + '" data-layer="all">' +
      '<span>All</span><span class="helper-note">(' + total + ")</span></button>";

    const layerPills = LAYERS.map((l) => {
      const active = worldState.activeLayer === l.id;
      const cnt = countForLayer(l.id);
      return (
        '<button type="button" class="layer-pill' + (active ? " is-active" : "") + '" data-layer="' + l.id + '">' +
        '<span class="layer-dot" aria-hidden="true"></span>' +
        "<span>" + App.esc(l.label) + "</span>" +
        '<span class="helper-note">(' + cnt + ")</span>" +
        "</button>"
      );
    }).join("");

    wrap.innerHTML = allPill + layerPills;
  }

  function renderMemoryList() {
    const list = document.getElementById("memoryList");
    if (!list) return;

    const filtered = worldState.activeLayer === "all"
      ? worldState.memoryItems
      : worldState.memoryItems.filter((m) => m.layer === worldState.activeLayer);

    if (!filtered.length) {
      const layerObj = LAYERS.find((l) => l.id === worldState.activeLayer) || LAYERS[0];
      list.innerHTML =
        '<div class="empty-state">' +
        '<h4 class="empty-title">Nothing saved in ' + App.esc(worldState.activeLayer === "all" ? "AUX's Brain" : layerObj.label) + " yet!</h4>" +
        '<p class="muted-copy">Teach AUX something fun above, or tap a starter memory below.</p>' +
        '<button type="button" class="btn btn-teal btn-sm" data-mem-starter="' + App.esc(layerObj.starter) + '" data-mem-layer="' + App.esc(layerObj.id) + '">' +
        "Try: \"" + App.esc(layerObj.starter) + "\"" +
        "</button>" +
        "</div>";
      return;
    }

    list.innerHTML = filtered.map((m) => {
      const lLabel = App.LAYER_LABELS[m.layer] || m.layer || "Memory";
      return (
        '<div class="memory-item" data-layer="' + App.esc(m.layer || "creator_profile") + '">' +
        '<div class="memory-copy">' +
        '<span class="memory-layer-tag">' + App.esc(lLabel) + "</span>" +
        '<p class="memory-statement">' + App.esc(m.statement || "") + "</p>" +
        "</div>" +
        '<button type="button" class="btn btn-danger btn-sm" data-forget-id="' + App.esc(m.id) + '">Forget</button>' +
        "</div>"
      );
    }).join("");
  }

  async function saveMemory(layer, statement) {
    const clean = String(statement || "").trim();
    if (!clean) {
      App.toast("Type something for AUX to remember first!", "warn");
      return;
    }
    const res = await App.api("/api/aux/memory", {
      method: "POST",
      body: { layer: layer || "creator_profile", statement: clean },
    });
    if (res.ok) {
      const inp = document.getElementById("memoryStatementInput");
      if (inp) inp.value = "";
      App.orbAction("success", "spark", "Remembered!");
      App.toast("Saved to AUX's Memory Brain!", "success");
      loadMemory();
    } else {
      App.toast((res.data && res.data.message) || "Could not save that memory right now.", "error");
    }
  }

  function bindEvents() {
    const refreshBtn = document.getElementById("refreshWorldBtn");
    if (refreshBtn) refreshBtn.addEventListener("click", refreshAll);

    const copyBtn = document.getElementById("copyServerBtn");
    if (copyBtn) {
      copyBtn.addEventListener("click", () => {
        const host = (document.getElementById("serverHostCode") || {}).textContent || "play.example.test";
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(host).then(() => {
            App.toast("Copied " + host + "!", "success");
          }).catch(() => {
            App.toast("Server address: " + host, "info");
          });
        } else {
          App.toast("Server address: " + host, "info");
        }
      });
    }

    // Edition toggle & friend form
    document.querySelectorAll(".edition-pill").forEach((pill) => {
      pill.addEventListener("click", () => selectEdition(pill.getAttribute("data-edition")));
    });

    const friendForm = document.getElementById("friendForm");
    if (friendForm) {
      friendForm.addEventListener("submit", (e) => {
        e.preventDefault();
        const inp = document.getElementById("friendNameInput");
        startFriendIntent("add", worldState.edition, inp ? inp.value : "");
      });
    }

    const friendConfirmBox = document.getElementById("friendConfirmBox");
    if (friendConfirmBox) {
      friendConfirmBox.addEventListener("click", (e) => {
        if (e.target.closest("#confirmFriendBtn")) confirmFriendIntent();
        else if (e.target.closest("#cancelFriendBtn")) {
          worldState.pendingFriendIntent = null;
          renderFriendConfirm();
        }
      });
    }

    const friendsList = document.getElementById("friendsList");
    if (friendsList) {
      friendsList.addEventListener("click", (e) => {
        const rem = e.target.closest("[data-friend-remove]");
        if (!rem) return;
        startFriendIntent(
          "remove",
          rem.getAttribute("data-friend-edition") || "bedrock",
          rem.getAttribute("data-friend-remove") || ""
        );
      });
    }

    // Rescue
    const rescueChips = document.getElementById("rescueQuickChips");
    if (rescueChips) {
      rescueChips.addEventListener("click", (e) => {
        const chip = e.target.closest("[data-rescue-pick]");
        if (!chip) return;
        const name = chip.getAttribute("data-rescue-pick") || "";
        const inp = document.getElementById("rescueNameInput");
        if (inp) inp.value = name;
        startRescueIntent(name);
      });
    }

    const rescueForm = document.getElementById("rescueForm");
    if (rescueForm) {
      rescueForm.addEventListener("submit", (e) => {
        e.preventDefault();
        const inp = document.getElementById("rescueNameInput");
        startRescueIntent(inp ? inp.value : "");
      });
    }

    const rescueConfirmBox = document.getElementById("rescueConfirmBox");
    if (rescueConfirmBox) {
      rescueConfirmBox.addEventListener("click", (e) => {
        if (e.target.closest("#confirmRescueBtn")) confirmRescueIntent();
        else if (e.target.closest("#cancelRescueBtn")) {
          worldState.pendingRescueIntent = null;
          renderRescueConfirm();
        }
      });
    }

    // Quest generator
    const questPills = document.getElementById("questModePills");
    if (questPills) {
      questPills.addEventListener("click", (e) => {
        const pill = e.target.closest(".quest-pill");
        if (pill) selectQuestMode(pill.getAttribute("data-qmode"));
      });
    }

    const questForm = document.getElementById("questForm");
    if (questForm) {
      questForm.addEventListener("submit", (e) => {
        e.preventDefault();
        rollQuestIdea();
      });
    }

    const questResultCard = document.getElementById("questResultCard");
    if (questResultCard) {
      questResultCard.addEventListener("click", (e) => {
        if (!e.target.closest("#questToSongBtn")) return;
        const idea = worldState.lastQuestIdea;
        if (!idea || !App.modules.studio || !App.modules.studio.prefillComposer) return;
        App.setTab("studio");
        App.modules.studio.prefillComposer({
          sounds_like: idea.music_vibe || "Epic Orchestral",
          about: idea.title + ": " + (idea.summary || ""),
          title: idea.title ? idea.title + " Anthem" : "",
        });
      });
    }

    // R15-B: Compact Server Details toggle + 4-Button World Switcher
    const srvDetailsBtn = document.getElementById("toggleServerDetailsBtn");
    if (srvDetailsBtn) {
      srvDetailsBtn.addEventListener("click", () => {
        const drawer = document.getElementById("serverDetailsDrawer");
        if (!drawer) return;
        const hidden = drawer.classList.toggle("hidden");
        srvDetailsBtn.setAttribute("aria-expanded", hidden ? "false" : "true");
        srvDetailsBtn.textContent = hidden ? "Info" : "Hide";
      });
    }

    const worldSwitcher = document.getElementById("worldSectionSwitcher");
    if (worldSwitcher) {
      worldSwitcher.addEventListener("click", (e) => {
        const btn = e.target.closest("[data-world-sec]");
        if (btn) selectWorldSection(btn.getAttribute("data-world-sec"));
      });
    }
    selectWorldSection(worldState.activeWorldSection);

    const toggleCoordFormBtn = document.getElementById("toggleCoordFormBtn");
    if (toggleCoordFormBtn) {
      toggleCoordFormBtn.addEventListener("click", () => setCoordFormOpen(!worldState.coordFormOpen));
    }

    const toggleCoordFiltersBtn = document.getElementById("toggleCoordFiltersBtn");
    if (toggleCoordFiltersBtn) {
      toggleCoordFiltersBtn.addEventListener("click", () => {
        const drawer = document.getElementById("coordFiltersDrawer");
        if (!drawer) return;
        const hidden = drawer.classList.toggle("hidden");
        toggleCoordFiltersBtn.setAttribute("aria-expanded", hidden ? "false" : "true");
        toggleCoordFiltersBtn.classList.toggle("is-selected", !hidden);
      });
    }

    const toggleCoordDistBtn = document.getElementById("toggleCoordDistBtn");
    if (toggleCoordDistBtn) {
      toggleCoordDistBtn.addEventListener("click", () => setCoordDistOpen(!worldState.coordDistOpen));
    }

    const toggleArchivedBtn = document.getElementById("toggleArchivedCoordsBtn");
    if (toggleArchivedBtn) {
      toggleArchivedBtn.addEventListener("click", () => {
        worldState.archivedOpen = !worldState.archivedOpen;
        loadWorldCoords();
      });
    }

    // R11-A MyCraft World Journal & Base Coords Timeline
    const coordForm = document.getElementById("worldCoordForm");
    if (coordForm) coordForm.addEventListener("submit", handleCoordSubmit);

    const cancelEditBtn = document.getElementById("cancelCoordEditBtn");
    if (cancelEditBtn) cancelEditBtn.addEventListener("click", cancelEditingCoord);

    ["coordDimSelect", "coordXInput", "coordZInput"].forEach((id) => {
      const el = document.getElementById(id);
      if (el) {
        el.addEventListener("input", updateCoordPortalPreview);
        el.addEventListener("change", updateCoordPortalPreview);
      }
    });
    updateCoordPortalPreview();

    const coordSearch = document.getElementById("coordSearchInput");
    if (coordSearch) {
      coordSearch.addEventListener("input", () => {
        worldState.coordSearchQuery = coordSearch.value || "";
        renderWorldCoords();
      });
    }

    const distFromSel = document.getElementById("coordDistFromSelect");
    if (distFromSel) {
      distFromSel.addEventListener("change", () => {
        worldState.coordDistFrom = distFromSel.value || "";
        renderCoordDistance();
      });
    }

    const distToSel = document.getElementById("coordDistToSelect");
    if (distToSel) {
      distToSel.addEventListener("change", () => {
        worldState.coordDistTo = distToSel.value || "";
        renderCoordDistance();
      });
    }

    const coordDimFilters = document.getElementById("coordDimFilters");
    if (coordDimFilters) {
      coordDimFilters.addEventListener("click", (e) => {
        const chip = e.target.closest("[data-coord-dim]");
        if (!chip) return;
        worldState.coordDimFilter = chip.getAttribute("data-coord-dim") || "all";
        renderWorldCoords();
      });
    }

    const coordTagFilter = document.getElementById("coordTagFilter");
    if (coordTagFilter) {
      coordTagFilter.addEventListener("change", () => {
        worldState.coordTagFilter = coordTagFilter.value || "all";
        renderWorldCoords();
      });
    }

    const toggleHistBtn = document.getElementById("toggleCoordHistoryBtn");
    if (toggleHistBtn) {
      toggleHistBtn.addEventListener("click", () => {
        worldState.coordShowHistory = !worldState.coordShowHistory;
        toggleHistBtn.setAttribute("aria-pressed", worldState.coordShowHistory ? "true" : "false");
        toggleHistBtn.classList.toggle("is-selected", worldState.coordShowHistory);
        toggleHistBtn.textContent = worldState.coordShowHistory ? "Hide Move History" : "Show Move History";
        loadWorldCoords();
      });
    }

    // R5-D MyCraft Style Helper tabs
    const styleTabs = document.getElementById("styleHelperTabs");
    if (styleTabs) {
      styleTabs.addEventListener("click", (e) => {
        const btn = e.target.closest("[data-style-tab]");
        if (!btn) return;
        worldState.styleTab = btn.getAttribute("data-style-tab") || "trim";
        renderStyleHelper();
      });
    }
    renderStyleHelper();

    // Ask Admin drawer
    const adminBtn = document.getElementById("toggleAdminDrawerBtn");
    if (adminBtn) {
      adminBtn.addEventListener("click", () => {
        const body = document.getElementById("adminDrawerBody");
        if (!body) return;
        const hidden = body.classList.toggle("hidden");
        adminBtn.setAttribute("aria-expanded", hidden ? "false" : "true");
        adminBtn.textContent = hidden ? "Open Drawer" : "Hide Drawer";
        if (!hidden) loadTickets();
      });
    }

    const ticketForm = document.getElementById("ticketForm");
    if (ticketForm) ticketForm.addEventListener("submit", startTicketIntent);

    const ticketConfirmBox = document.getElementById("ticketConfirmBox");
    if (ticketConfirmBox) {
      ticketConfirmBox.addEventListener("click", (e) => {
        if (e.target.closest("#confirmTicketBtn")) confirmTicketIntent();
        else if (e.target.closest("#cancelTicketBtn")) {
          worldState.pendingTicketIntent = null;
          renderTicketConfirm();
        }
      });
    }

    // R21-B: Local In-Browser Backup ZIP Verifier
    const verifyBtn = document.getElementById("verifyBackupBtn");
    const verifyInp = document.getElementById("verifyBackupInput");
    if (verifyBtn && verifyInp) {
      verifyBtn.addEventListener("click", () => {
        verifyInp.value = "";
        verifyInp.click();
      });
      verifyInp.addEventListener("change", async () => {
        const file = verifyInp.files && verifyInp.files[0];
        if (!file) return;
        verifyBtn.disabled = true;
        verifyBtn.textContent = "Checking backup...";
        try {
          const report = await verifyBackupZipFile(file);
          renderBackupVerifyReport(report);
          if (report.status === "ok") {
            App.orbAction("success", "spark", "Backup verified!");
            App.toast("All good! Your backup ZIP checked out 100%!", "success");
          } else if (report.status === "warn") {
            App.toast("Backup ZIP is readable with a few notes.", "warn");
          } else {
            App.toast("Backup check found an issue.", "error");
          }
        } catch (_err) {
          renderBackupVerifyReport({
            ok: false,
            status: "error",
            summary: "Could not read that file as a ZIP archive.",
            entryCount: 0,
            validJsonCount: 0,
            mediaOkCount: 0,
            warningsCount: 0,
            errorsCount: 1,
            missingExpected: [],
          });
        } finally {
          verifyBtn.disabled = false;
          verifyBtn.textContent = "Check My Backup (.zip)";
        }
      });
    }

    // R26-D: 100% local zero-upload Save Spots (.txt) export
    const exportCoordsBtn = document.getElementById("exportCoordsTxtBtn");
    if (exportCoordsBtn) {
      exportCoordsBtn.addEventListener("click", () => {
        downloadSpotsTxt();
      });
    }

    // R24-D: Local zero-upload Minecraft pack (.mcpack / .zip) pre-flight inspector
    const verifyPackBtn = document.getElementById("verifyPackBtn");
    const verifyPackInput = document.getElementById("verifyPackInput");
    if (verifyPackBtn && verifyPackInput) {
      verifyPackBtn.addEventListener("click", () => {
        verifyPackInput.value = "";
        verifyPackInput.click();
      });
      verifyPackInput.addEventListener("change", async () => {
        const file = verifyPackInput.files && verifyPackInput.files[0];
        if (!file) return;
        verifyPackBtn.disabled = true;
        verifyPackBtn.textContent = "Checking pack...";
        try {
          const report = await inspectMinecraftPackFile(file);
          renderPackPreflightReport(report);
          if (report.status === "ok") {
            App.orbAction("success", "spark", "Pack checked!");
            App.toast("Awesome! Your Minecraft pack checked out clean!", "success");
          } else if (report.status === "warn") {
            App.toast("Pack looks valid with a quick note to check.", "warn");
          } else {
            App.toast("Pack check found a problem to fix.", "error");
          }
        } catch (_err) {
          renderPackPreflightReport({
            ok: false,
            status: "error",
            edition: "unknown",
            editionLabel: "Unknown Pack",
            packName: "",
            packDescription: "",
            formatLabel: "",
            uuidOk: null,
            iconStatus: "none",
            iconWidth: 0,
            iconHeight: 0,
            entryCount: 0,
            oggOkCount: 0,
            oggBadCount: 0,
            errorsCount: 1,
            warningsCount: 0,
            issues: ["Could not read that file as a Minecraft pack archive."],
            notes: [],
            fixTipKey: "corrupt_zip",
            fixTips: [PACK_FIX_TEMPLATES.corrupt_zip],
            summary: "Could not read that file as a ZIP or .mcpack archive.",
          });
        } finally {
          verifyPackBtn.disabled = false;
          verifyPackBtn.textContent = "Check Minecraft Pack (.mcpack / .zip)";
        }
      });
    }

    // R23-D: Remember for next time sticky return note
    const nextNoteForm = document.getElementById("worldNextNoteForm");
    const nextNoteInput = document.getElementById("worldNextNoteInput");
    const nextNoteClearBtn = document.getElementById("worldNextNoteClearBtn");
    if (nextNoteInput) {
      nextNoteInput.addEventListener("input", () => {
        worldState.nextNoteDirty = nextNoteInput.value !== (worldState.nextNote || "");
        setNextNoteStatus("", false);
        syncNextNoteUi({ preserveInput: true });
      });
    }
    if (nextNoteForm) {
      nextNoteForm.addEventListener("submit", (e) => {
        e.preventDefault();
        saveNextNote(nextNoteInput ? nextNoteInput.value : "");
      });
    }
    if (nextNoteClearBtn) {
      nextNoteClearBtn.addEventListener("click", () => {
        clearNextNote();
      });
    }

    // Memory Brain
    const layerPills = document.getElementById("brainLayerPills");
    if (layerPills) {
      layerPills.addEventListener("click", (e) => {
        const pill = e.target.closest("[data-layer]");
        if (!pill) return;
        worldState.activeLayer = pill.getAttribute("data-layer") || "all";
        const sel = document.getElementById("memoryLayerSelect");
        if (sel && worldState.activeLayer !== "all") {
          sel.value = worldState.activeLayer;
        }
        renderLayerPills();
        renderMemoryList();
      });
    }

    const memForm = document.getElementById("memoryForm");
    if (memForm) {
      memForm.addEventListener("submit", (e) => {
        e.preventDefault();
        const sel = document.getElementById("memoryLayerSelect");
        const inp = document.getElementById("memoryStatementInput");
        saveMemory(sel ? sel.value : "creator_profile", inp ? inp.value : "");
      });
    }

    const memList = document.getElementById("memoryList");
    if (memList) {
      memList.addEventListener("click", async (e) => {
        const starterBtn = e.target.closest("[data-mem-starter]");
        if (starterBtn) {
          saveMemory(starterBtn.getAttribute("data-mem-layer"), starterBtn.getAttribute("data-mem-starter"));
          return;
        }
        const forgetBtn = e.target.closest("[data-forget-id]");
        if (forgetBtn) {
          const id = forgetBtn.getAttribute("data-forget-id") || "";
          const res = await App.api("/api/aux/memory/" + encodeURIComponent(id), { method: "DELETE" });
          if (res.ok) {
            App.toast("Forgotten! AUX removed that memory.", "info");
            loadMemory();
          } else {
            App.toast("Could not remove that memory right now.", "error");
          }
        }
      });
    }
  }

  /* ========================
     R23-D: WORLD "REMEMBER FOR NEXT TIME" STICKY RETURN NOTE (pure DOM textContent)
     ======================== */
  const NEXT_NOTE_MAX = 200;

  function setNextNoteStatus(msg, isError) {
    const el = document.getElementById("worldNextNoteStatus");
    if (!el) return;
    const text = String(msg || "").trim();
    if (!text) {
      el.textContent = "";
      el.classList.add("hidden");
      el.classList.remove("is-error");
      return;
    }
    el.textContent = text;
    el.classList.remove("hidden");
    el.classList.toggle("is-error", Boolean(isError));
  }

  function syncNextNoteUi(opts) {
    const o = opts || {};
    const inp = document.getElementById("worldNextNoteInput");
    const countEl = document.getElementById("worldNextNoteCount");
    const clearBtn = document.getElementById("worldNextNoteClearBtn");
    const saveBtn = document.getElementById("worldNextNoteSaveBtn");

    if (inp && !o.preserveInput) {
      inp.value = worldState.nextNote || "";
      worldState.nextNoteDirty = false;
    }
    const val = inp ? inp.value : (worldState.nextNote || "");
    if (countEl) {
      countEl.textContent = val.length + " / " + NEXT_NOTE_MAX;
    }
    if (clearBtn) {
      const hasAny = Boolean(String(worldState.nextNote || "").trim() || String(val || "").trim());
      clearBtn.classList.toggle("hidden", !hasAny);
      clearBtn.disabled = Boolean(worldState.nextNoteBusy);
    }
    if (saveBtn) {
      saveBtn.disabled = Boolean(worldState.nextNoteBusy);
    }
  }

  async function loadNextNote() {
    const res = await App.api("/api/aux/world/next-note");
    if (!res.ok || !res.data) return;
    worldState.nextNote = String(res.data.note || "");
    worldState.nextNoteUpdatedAt = res.data.updated_at || null;
    syncNextNoteUi({ preserveInput: worldState.nextNoteDirty });
  }

  async function saveNextNote(rawText) {
    if (worldState.nextNoteBusy) return;
    const cleaned = String(rawText == null ? "" : rawText).trim();
    if (!cleaned) {
      await clearNextNote();
      return;
    }
    if (cleaned.length > NEXT_NOTE_MAX) {
      setNextNoteStatus("Keep your note under " + NEXT_NOTE_MAX + " letters!", true);
      return;
    }
    worldState.nextNoteBusy = true;
    syncNextNoteUi({ preserveInput: true });
    setNextNoteStatus("Saving...", false);

    const res = await App.api("/api/aux/world/next-note", {
      method: "PUT",
      body: { note: cleaned },
    });

    worldState.nextNoteBusy = false;
    if (res.ok && res.data) {
      worldState.nextNote = String(res.data.note || "");
      worldState.nextNoteUpdatedAt = res.data.updated_at || null;
      worldState.nextNoteDirty = false;
      syncNextNoteUi({ preserveInput: false });
      setNextNoteStatus(worldState.nextNote ? "Saved for next time!" : "Note cleared!", false);
      App.toast(worldState.nextNote ? "Saved for next time!" : "Note cleared!", "success");
    } else {
      syncNextNoteUi({ preserveInput: true });
      const errMsg = (res.data && (res.data.message || res.data.error)) || "Could not save that note right now.";
      setNextNoteStatus(errMsg, true);
      App.toast(errMsg, "error");
    }
  }

  async function clearNextNote() {
    if (worldState.nextNoteBusy) return;
    worldState.nextNoteBusy = true;
    syncNextNoteUi({ preserveInput: true });

    const res = await App.api("/api/aux/world/next-note", {
      method: "DELETE",
    });

    worldState.nextNoteBusy = false;
    if (res.ok) {
      worldState.nextNote = "";
      worldState.nextNoteUpdatedAt = null;
      worldState.nextNoteDirty = false;
      syncNextNoteUi({ preserveInput: false });
      setNextNoteStatus("Note cleared!", false);
      App.toast("Note cleared!", "info");
    } else {
      syncNextNoteUi({ preserveInput: true });
      const errMsg = (res.data && (res.data.message || res.data.error)) || "Could not clear that note right now.";
      setNextNoteStatus(errMsg, true);
      App.toast(errMsg, "error");
    }
  }

  function refreshAll() {
    loadWorlds();
    loadFriends();
    loadWorldCoords();
    loadNextNote();
    loadMemory();
  }

  App.modules.world = {
    init: bindEvents,
    onUnlock: refreshAll,
    refreshAll,
    loadWorlds,
    loadWorldCoords,
    loadNextNote,
    saveNextNote,
    clearNextNote,
    loadMemory,
    selectWorldSection,
    computePortalTwin,
    computeCoordDistance,
    computeCoordDimCounts,
    formatTpCommand,
    formatSpotShareCard,
    buildSpotsExportText,
    downloadSpotsTxt,
    verifyBackupZipFile,
    inspectMinecraftPackFile,
    parsePngIhdr,
    sha256HexBytes,
    rollQuestFromCard(payload) {
      selectWorldSection("friends");
      const theme = (payload && payload.theme) || "";
      rollQuestIdea(theme);
    },
  };
})();
