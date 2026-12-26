/* AUX v2.0 Song Lab + My Vault + Custom Purple/Teal Waveform Player */
(() => {
  "use strict";

  const App = window.AuxApp;
  if (!App) return;

  const DEFAULT_DISC_SLOTS = [
    { id: "cat", label: "Cat" },
    { id: "blocks", label: "Blocks" },
    { id: "chirp", label: "Chirp" },
    { id: "far", label: "Far" },
    { id: "mall", label: "Mall" },
    { id: "mellohi", label: "Mellohi" },
    { id: "stal", label: "Stal" },
    { id: "strad", label: "Strad" },
    { id: "ward", label: "Ward" },
    { id: "wait", label: "Wait" },
    { id: "otherside", label: "Otherside" },
    { id: "pigstep", label: "Pigstep" },
  ];

  const DEFAULT_SFX_SLOTS = [
    {
      id: "level_up",
      label: "Level Up",
      java_sound: "entity.player.levelup",
      bedrock_sound: "random.levelup",
      java_cmd: "/playsound minecraft:entity.player.levelup master @s",
      bedrock_cmd: "/playsound random.levelup @s",
    },
    {
      id: "boss_entrance",
      label: "Boss Entrance",
      java_sound: "entity.ender_dragon.growl",
      bedrock_sound: "mob.enderdragon.growl",
      java_cmd: "/playsound minecraft:entity.ender_dragon.growl master @s",
      bedrock_cmd: "/playsound mob.enderdragon.growl @s",
    },
    {
      id: "victory_fanfare",
      label: "Victory Fanfare",
      java_sound: "ui.toast.challenge_complete",
      bedrock_sound: "random.totem",
      java_cmd: "/playsound minecraft:ui.toast.challenge_complete master @s",
      bedrock_cmd: "/playsound random.totem @s",
    },
  ];

  const DEFAULT_VOICE_FX_PRESETS = [
    { id: "epic_announcer", label: "Epic Announcer", hint: "Deep radio punch for YouTube intros", audition_secs: 8 },
    { id: "cave_echo", label: "Cave Echo", hint: "Deep Dark cavern reverb tail", audition_secs: 8 },
    { id: "robot_8bit", label: "8-Bit Robot", hint: "Retro arcade bit-crushed voice", audition_secs: 8 },
    { id: "stadium", label: "Stadium", hint: "Big arena crowd echo", audition_secs: 8 },
  ];

  const MAX_LOOP_DECODE_BYTES = 25 * 1024 * 1024;

  const studioState = {
    mode: "vocal_song",
    durationSecs: 30,
    activeJobId: "",
    pollTimer: 0,
    vaultKind: "all",
    vaultSearchQuery: "",
    vaultExpiringOnly: false,
    vaultPinnedOnly: false,
    vaultSort: "newest",
    vaultFiltersOpen: false,
    studioToolsMenuOpen: false,
    activeStudioTool: "",
    expandedVaultCards: {},
    mcOpenVaultCards: {},
    pinnedCount: 0,
    maxPins: 5,
    unpinArmedId: "",
    unpinArmTimer: 0,
    renameItemId: "",
    deleteArmedId: "",
    deleteArmTimer: 0,
    discSlots: DEFAULT_DISC_SLOTS.slice(),
    sfxSlots: DEFAULT_SFX_SLOTS.slice(),
    voiceFxPresets: DEFAULT_VOICE_FX_PRESETS.slice(),
    selectedVoiceFx: {},
    voiceFxBlobUrls: {},
    selectedDiscs: {},
    openVideos: {},
    orbBeatTimer: 0,
    auditionAudio: null,
    auditionBlobUrl: "",
    albumRows: [],
    remixOfId: "",
    remixOfTitle: "",
    lastLyricsBpm: null,
    selectedPackIcons: {},
    milestones: [],
  };

  const packIconState = {
    loadedId: "",
    explicitSelection: "",
    img: null,
    zoom: 1.0,
    panX: 0,
    panY: 0,
    dragging: false,
    dragStartX: 0,
    dragStartY: 0,
    basePanX: 0,
    basePanY: 0,
  };

  function isAudioVaultItem(v) {
    if (!v) return false;
    if (typeof App.isVaultItemActive === "function" && !App.isVaultItemActive(v)) {
      return false;
    }
    const cat = String(v.category || "").toLowerCase();
    const kind = String(v.kind || "").toLowerCase();
    if (
      cat === "thumbnail" ||
      cat === "pack_icon" ||
      kind === "thumbnail" ||
      kind === "pack_icon" ||
      kind === "overlay_thumb"
    ) {
      return false;
    }
    return true;
  }

  function isThumbnailVaultItem(v) {
    if (!v) return false;
    const cat = String(v.category || "").toLowerCase();
    const kind = String(v.kind || "").toLowerCase();
    if (cat === "pack_icon" || kind === "pack_icon") return false;
    return cat === "thumbnail" || kind === "thumbnail" || kind === "overlay_thumb";
  }

  function isPackIconVaultItem(v) {
    if (!v) return false;
    return String(v.category || "").toLowerCase() === "pack_icon" || String(v.kind || "").toLowerCase() === "pack_icon";
  }

  /* ========================
     R10-E: CREATOR SONG SHEET (shared text renderer for Copy + Download .txt)
     ======================== */
  function safeSheetFilename(title) {
    const clean = String(title || "aux-song")
      .replace(/[\r\n\t]+/g, " ")
      .replace(/[^a-zA-Z0-9_-]+/g, "-")
      .replace(/^-+|-+$/g, "")
      .slice(0, 48);
    return (clean || "aux-song") + "-song-sheet.txt";
  }

  function formatSongSheet(item, extras) {
    const meta = extras || {};
    const title = String((item && item.title) || meta.title || "Untitled Song").replace(/[\r\n]+/g, " ").trim();
    const vibe = String((item && item.sounds_like) || meta.vibe || "").replace(/[\r\n]+/g, " ").trim();
    const about = String((item && item.about) || meta.about || "").replace(/[\r\n]+/g, " ").trim();
    const rawBpm = meta.bpm != null ? meta.bpm : (item && item.bpm != null ? item.bpm : null);
    const bpmNum = Number(rawBpm);
    const bpmText = (rawBpm !== null && rawBpm !== "" && Number.isFinite(bpmNum) && bpmNum > 0)
      ? String(Math.round(bpmNum))
      : "";
    const discSlot = meta.disc || (item && item.id ? getSelectedDisc(item.id) : "");
    const discObj = studioState.discSlots.find((s) => s.id === discSlot);
    const discText = discSlot ? (discObj ? (discObj.label + " (" + discSlot + ")") : discSlot) : "";
    const lyricsRaw = String((meta.lyrics != null ? meta.lyrics : (item && item.lyrics)) || "")
      .replace(/\r\n/g, "\n")
      .replace(/\r/g, "\n")
      .trim();

    const lines = [
      "AUX CREATOR SONG SHEET",
      "======================",
      "Title: " + title,
      "Vibe: " + vibe,
      "About: " + about,
      "BPM: " + bpmText,
      "Minecraft Disc Slot: " + discText,
      "",
      "Lyrics:",
      lyricsRaw || "(Instrumental or no lyrics saved yet)",
      "",
    ];
    return lines.join("\n");
  }

  function copySongSheetText(sheetText) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(sheetText).then(() => {
        App.toast("Copied Song Sheet!", "success");
      }).catch(() => {
        App.toast("Song Sheet ready to download!", "info");
      });
    } else {
      App.toast("Song Sheet ready to download!", "info");
    }
  }

  function downloadSongSheetText(sheetText, title) {
    const blob = new Blob([sheetText], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = safeSheetFilename(title);
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.setTimeout(() => {
      try { URL.revokeObjectURL(url); } catch (_err) {}
    }, 1000);
    App.toast("Downloaded Song Sheet (.txt)!", "success");
  }

  function getSelectedPackIcon(itemId) {
    return studioState.selectedPackIcons[itemId] || "";
  }

  const MAX_SOUNDBOARD_PCM_BYTES = 24 * 1024 * 1024;
  const MAX_SOUNDBOARD_FETCH_BYTES = 12 * 1024 * 1024;
  const MAX_SOUNDBOARD_VOICES = 6;

  const soundboardState = {
    pads: [],
    audioCtx: null,
    bufferPool: new Map(),
    pcmBytesTotal: 0,
    activeVoices: [],
    fallbackAudios: new Map(),
  };

  /* Safe timer-driven presence.impulse() while audio plays (zero Web Audio hijack) */
  function startOrbBeatPulse() {
    if (studioState.orbBeatTimer) return;
    App.orbAction("acting", "spark", "Jamming!");
    studioState.orbBeatTimer = window.setInterval(() => {
      let anyPlaying = false;
      App.state.audioElements.forEach((a) => {
        if (!a.paused && !a.ended) anyPlaying = true;
      });
      if (!anyPlaying) {
        stopOrbBeatPulse();
        return;
      }
      App.orbAction("acting", "spark");
    }, 750);
  }

  function stopOrbBeatPulse() {
    if (studioState.orbBeatTimer) {
      window.clearInterval(studioState.orbBeatTimer);
      studioState.orbBeatTimer = 0;
      App.orbAction("idle", "", "Ready to create");
    }
  }

  function stopAuditionPlayback() {
    if (studioState.auditionAudio) {
      try { studioState.auditionAudio.pause(); } catch (_err) {}
    }
    stopOrbBeatPulse();
  }

  async function auditionArchiveCue(url, statusMountEl, triggerBtn) {
    const clean = App.safeUrl(url);
    if (!clean) return;
    const origLabel = triggerBtn ? triggerBtn.textContent : "";
    if (triggerBtn) {
      triggerBtn.disabled = true;
      triggerBtn.textContent = "Checking pack...";
    }

    try {
      const headers = {};
      if (App.state.sessionId) headers["X-Aux-Session"] = App.state.sessionId;
      const resp = await fetch(clean, { credentials: "same-origin", headers });
      if (!resp.ok) {
        let msg = "Could not audition that cue (" + resp.status + ")";
        try {
          const j = await resp.json();
          if (j && j.message) msg = j.message;
        } catch (_err) {}
        App.toast(msg, "error");
        return;
      }

      const cueKey = resp.headers.get("X-Cue-Key") || "verified_cue";
      const archiveEntry = resp.headers.get("X-Archive-Entry") || "sound.ogg";
      const archiveFormat = resp.headers.get("X-Archive-Format") || "pack";
      const blob = await resp.blob();

      if (studioState.auditionBlobUrl) {
        try { URL.revokeObjectURL(studioState.auditionBlobUrl); } catch (_err) {}
      }
      const blobUrl = URL.createObjectURL(blob);
      studioState.auditionBlobUrl = blobUrl;

      if (!studioState.auditionAudio) {
        const a = document.createElement("audio");
        a.preload = "auto";
        a.addEventListener("play", startOrbBeatPulse);
        a.addEventListener("pause", stopOrbBeatPulse);
        a.addEventListener("ended", stopOrbBeatPulse);
        App.registerAudio(a);
        studioState.auditionAudio = a;
      }

      App.pauseAllAudio(studioState.auditionAudio);
      studioState.auditionAudio.src = blobUrl;
      studioState.auditionAudio.play().catch(() => {
        App.toast("Cue verified! Tap Audition again to play sound.", "info");
      });

      if (statusMountEl) {
        statusMountEl.classList.remove("hidden");
        statusMountEl.textContent = "";
        const txt = document.createElement("span");
        txt.textContent = "Verified cue (" + archiveFormat + "): " + cueKey + " -> " + archiveEntry;
        const stopBtn = document.createElement("button");
        stopBtn.type = "button";
        stopBtn.className = "btn btn-ghost btn-sm";
        stopBtn.textContent = "Stop";
        stopBtn.addEventListener("click", stopAuditionPlayback);
        statusMountEl.appendChild(txt);
        statusMountEl.appendChild(stopBtn);
      }

      App.orbAction("success", "burst", "Cue verified!");
      App.toast("Verified archive cue: " + cueKey, "success");
    } catch (_err) {
      App.toast("Could not audition that archive cue right now.", "warn");
    } finally {
      if (triggerBtn) {
        triggerBtn.disabled = false;
        triggerBtn.textContent = origLabel;
      }
    }
  }

  const loopState = {
    item: null,
    duration: 30,
    start: 0,
    end: 10,
    crossfade: 0.6,
    peaks: [],
    audioCtx: null,
    audioBuffer: null,
    bufferItemId: "",
    previewSource: null,
    activeHandle: "",
  };

  function getSelectedVoiceFx(itemId) {
    return studioState.selectedVoiceFx[itemId] || "epic_announcer";
  }

  function buildVoiceFxBox(item) {
    const id = String(item.id || "");
    const chosen = getSelectedVoiceFx(id);

    const box = document.createElement("div");
    box.className = "voice-fx-box";
    box.setAttribute("data-voice-fx-box", id);

    const row = document.createElement("div");
    row.className = "voice-fx-row";

    const sel = document.createElement("select");
    sel.className = "select-input voice-fx-select";
    sel.setAttribute("data-voice-fx-select", id);
    sel.setAttribute("aria-label", "Voice FX preset");
    studioState.voiceFxPresets.forEach((pr) => {
      const opt = document.createElement("option");
      opt.value = pr.id;
      opt.textContent = "FX: " + pr.label;
      if (pr.id === chosen) opt.selected = true;
      sel.appendChild(opt);
    });

    const audBtn = document.createElement("button");
    audBtn.type = "button";
    audBtn.className = "btn btn-ghost btn-sm";
    audBtn.setAttribute("data-voice-fx-audition", id);
    audBtn.textContent = "Audition 8s";

    const saveBtn = document.createElement("button");
    saveBtn.type = "button";
    saveBtn.className = "btn btn-teal btn-sm";
    saveBtn.setAttribute("data-voice-fx-save", id);
    saveBtn.textContent = "Save FX Clip";

    row.appendChild(sel);
    row.appendChild(audBtn);
    row.appendChild(saveBtn);

    const audioMount = document.createElement("div");
    audioMount.className = "voice-fx-audio-wrap hidden";
    audioMount.setAttribute("data-voice-fx-player", id);

    const note = document.createElement("p");
    note.className = "mc-hint";
    note.textContent = "Voice FX Studio: Audition 8s before saving! Inherits source expiry (keeps original clip safe).";

    box.appendChild(row);
    box.appendChild(audioMount);
    box.appendChild(note);
    return box;
  }

  async function loadVoiceFxPresets() {
    const res = await App.api("/api/aux/voice-fx/presets", { allow401: true });
    if (res.ok && res.data && Array.isArray(res.data.presets) && res.data.presets.length) {
      studioState.voiceFxPresets = res.data.presets;
    }
  }

  async function runVoiceFx(itemId, audition, btnEl) {
    const preset = getSelectedVoiceFx(itemId);
    const origText = btnEl ? btnEl.textContent : "";
    if (btnEl) {
      btnEl.disabled = true;
      btnEl.textContent = audition ? "Auditioning..." : "Applying FX...";
    }
    App.orbAction("acting", "spark", audition ? "Previewing Voice FX..." : "Saving Voice FX...");

    const box = btnEl ? btnEl.closest("[data-voice-fx-box]") : null;
    const mount = box ? box.querySelector("[data-voice-fx-player]") : null;

    try {
      const headers = {
        Accept: "application/json, audio/*",
        "Content-Type": "application/json",
      };
      if (App.state.sessionId) headers["X-Aux-Session"] = App.state.sessionId;
      if (App.state.csrfToken) headers["X-CSRF-Token"] = App.state.csrfToken;

      const resp = await fetch("/api/aux/vault/" + encodeURIComponent(itemId) + "/voice-fx", {
        method: "POST",
        credentials: "same-origin",
        headers,
        body: JSON.stringify({ preset, audition: Boolean(audition) }),
      });

      const ct = String(resp.headers.get("content-type") || "").toLowerCase();
      if (!resp.ok) {
        let msg = "Could not run Voice FX (" + resp.status + ")";
        if (ct.indexOf("application/json") !== -1) {
          try {
            const errJson = await resp.json();
            if (errJson && errJson.message) msg = errJson.message;
          } catch (_err) {}
        }
        App.toast(msg, "error");
        return;
      }

      if (audition) {
        let srcUrl = "";
        if (ct.indexOf("audio/") !== -1 || ct.indexOf("application/octet-stream") !== -1) {
          const blob = await resp.blob();
          if (studioState.voiceFxBlobUrls[itemId]) {
            try { URL.revokeObjectURL(studioState.voiceFxBlobUrls[itemId]); } catch (_err) {}
          }
          srcUrl = URL.createObjectURL(blob);
          studioState.voiceFxBlobUrls[itemId] = srcUrl;
        } else {
          const data = await resp.json();
          const b64 = data && (data.audio_base64 || data.preview_base64);
          if (b64) {
            const raw = atob(String(b64).replace(/^data:audio\/[^;]+;base64,/, ""));
            const bytes = new Uint8Array(raw.length);
            for (let i = 0; i < raw.length; i += 1) bytes[i] = raw.charCodeAt(i);
            const blob = new Blob([bytes], { type: (data && data.mime) || "audio/mpeg" });
            if (studioState.voiceFxBlobUrls[itemId]) {
              try { URL.revokeObjectURL(studioState.voiceFxBlobUrls[itemId]); } catch (_err) {}
            }
            srcUrl = URL.createObjectURL(blob);
            studioState.voiceFxBlobUrls[itemId] = srcUrl;
          } else {
            srcUrl = App.safeUrl(
              (data && (data.preview_url || data.audio_url || (data.item && data.item.urls && data.item.urls.stream))) || ""
            );
          }
        }

        if (mount && srcUrl) {
          mount.classList.remove("hidden");
          mount.textContent = "";
          const label = document.createElement("span");
          label.className = "playsound-label";
          const presetObj = studioState.voiceFxPresets.find((p) => p.id === preset);
          label.textContent = "8s Audition (" + (presetObj ? presetObj.label : preset) + "):";
          const audio = document.createElement("audio");
          audio.className = "voice-fx-audio";
          audio.controls = true;
          audio.preload = "auto";
          audio.src = srcUrl;
          audio.addEventListener("play", () => {
            App.pauseAllAudio(audio);
            startOrbBeatPulse();
          });
          audio.addEventListener("pause", stopOrbBeatPulse);
          audio.addEventListener("ended", stopOrbBeatPulse);
          App.registerAudio(audio);
          mount.appendChild(label);
          mount.appendChild(audio);
          App.pauseAllAudio(audio);
          audio.play().catch(() => {});
        }
        App.orbAction("success", "spark", "Audition ready!");
        App.toast("Playing 8s FX audition!", "success");
      } else {
        App.orbAction("success", "boom", "FX clip saved!");
        App.toast("Saved FX clip to My Vault (inherits source expiry)!", "success");
        loadVault();
      }
    } catch (_err) {
      App.toast("Could not reach Voice FX Studio right now.", "warn");
    } finally {
      if (btnEl) {
        btnEl.disabled = false;
        btnEl.textContent = origText;
      }
    }
  }

  function getSelectedDisc(itemId) {
    return studioState.selectedDiscs[itemId] || "cat";
  }

  function buildMinecraftExportHtml(item, safeName) {
    const id = String(item.id || "");
    const urls = item.urls || {};
    const javaBase = App.safeUrl(urls.minecraft_pack || ("/api/aux/vault/" + encodeURIComponent(id) + "/minecraft-pack.zip"));
    const bedrockBase = App.safeUrl(urls.minecraft_bedrock_pack || ("/api/aux/vault/" + encodeURIComponent(id) + "/minecraft-pack.mcpack"));
    const chosen = getSelectedDisc(id);
    const optionsHtml = studioState.discSlots.map((slot) => {
      const sel = slot.id === chosen ? " selected" : "";
      return '<option value="' + App.esc(slot.id) + '"' + sel + ">Disc: " + App.esc(slot.label || slot.id) + "</option>";
    }).join("");

    const packIcons = App.state.vaultItems.filter(isPackIconVaultItem);
    const chosenIcon = getSelectedPackIcon(id);
    const iconSelectHtml = packIcons.length
      ? '<select class="select-input" data-icon-select="' + App.esc(id) + '" aria-label="Custom pack icon">' +
        '<option value="">Icon: Auto</option>' +
        packIcons.map((ic) => {
          const sel = ic.id === chosenIcon ? " selected" : "";
          return '<option value="' + App.esc(ic.id) + '"' + sel + ">Icon: " + App.esc(ic.title || ic.id) + "</option>";
        }).join("") +
        "</select>"
      : "";

    return (
      '<div class="mc-export-box">' +
      '<div class="mc-export-row">' +
      '<select class="select-input disc-slot-select" data-disc-select="' + App.esc(id) + '" aria-label="Minecraft disc slot">' +
      optionsHtml +
      "</select>" +
      iconSelectHtml +
      '<button type="button" class="btn btn-teal btn-sm" data-mc-dl="java" data-mc-id="' + App.esc(id) + '" data-mc-base="' + App.esc(javaBase) + '" data-mc-name="' + App.esc(safeName) + '">Java (.zip)</button>' +
      '<button type="button" class="btn btn-primary btn-sm" data-mc-dl="bedrock" data-mc-id="' + App.esc(id) + '" data-mc-base="' + App.esc(bedrockBase) + '" data-mc-name="' + App.esc(safeName) + '">Bedrock (.mcpack)</button>' +
      "</div>" +
      '<div class="mc-export-row">' +
      '<button type="button" class="btn btn-ghost btn-sm" data-disc-audition="java" data-mc-id="' + App.esc(id) + '">Audition Cue (Java)</button>' +
      '<button type="button" class="btn btn-ghost btn-sm" data-disc-audition="bedrock" data-mc-id="' + App.esc(id) + '">Audition Cue (Bedrock)</button>' +
      "</div>" +
      '<div class="audition-status hidden" data-disc-audition-status="' + App.esc(id) + '" aria-live="polite"></div>' +
      '<p class="mc-hint">Pick a disc to replace! Java (.zip) is for PC &amp; Mac; Bedrock (.mcpack) opens right in iPad, Console &amp; Windows.</p>' +
      "</div>"
    );
  }

  const STAGE_COPY = {
    QUEUED: "Getting the studio ready...",
    WAKING_GPU: "Starting studio computer...",
    GENERATING: "Writing the music...",
    MASTERING: "Polishing audio...",
    READY: "Ready!",
    FAILED: "Studio hit a snag",
  };

  const STAGE_ORDER = ["WAKING_GPU", "GENERATING", "MASTERING", "READY"];

  function hashBars(seedStr, count) {
    let h = 2166136261;
    const s = String(seedStr || "aux-wave");
    for (let i = 0; i < s.length; i += 1) {
      h ^= s.charCodeAt(i);
      h = Math.imul(h, 16777619);
    }
    const bars = [];
    for (let i = 0; i < count; i += 1) {
      h ^= h << 13;
      h ^= h >>> 17;
      h ^= h << 5;
      const raw = (Math.abs(h) % 1000) / 1000;
      const edgeEnv = Math.sin(((i + 0.5) / count) * Math.PI);
      bars.push(0.22 + (0.28 + raw * 0.5) * (0.45 + edgeEnv * 0.55));
    }
    return bars;
  }

  function formatTime(secs) {
    const n = Number.isFinite(secs) && secs >= 0 ? Math.floor(secs) : 0;
    const m = Math.floor(n / 60);
    const s = n % 60;
    return m + ":" + (s < 10 ? "0" : "") + s;
  }

  function drawWaveform(canvas, bars, progress, playing, tick) {
    const rect = canvas.getBoundingClientRect();
    const cssW = Math.max(120, Math.round(rect.width || 240));
    const cssH = Math.max(40, Math.round(rect.height || 52));
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const w = Math.round(cssW * dpr);
    const h = Math.round(cssH * dpr);
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
    }
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.clearRect(0, 0, w, h);

    const n = bars.length;
    const gap = Math.max(2, Math.round(2 * dpr));
    const barW = Math.max(2, Math.floor((w - gap * (n - 1)) / n));
    const totalW = n * barW + (n - 1) * gap;
    const offsetX = Math.max(0, Math.floor((w - totalW) / 2));
    const midY = h / 2;

    for (let i = 0; i < n; i += 1) {
      const ratio = i / n;
      let amp = bars[i];
      if (playing) {
        amp = Math.min(1, amp * (0.86 + 0.22 * Math.sin(tick * 0.008 + i * 0.55)));
      }
      const barH = Math.max(Math.round(5 * dpr), Math.round(amp * (h - 6 * dpr)));
      const x = offsetX + i * (barW + gap);
      const y = Math.round(midY - barH / 2);

      if (ratio <= progress) {
        ctx.fillStyle = "#73E7D3";
      } else {
        ctx.fillStyle = i % 3 === 0 ? "#D2BCFF" : "#A883FF";
      }
      ctx.fillRect(x, y, barW, barH);
    }
  }

  function mountWaveformPlayer(container, item) {
    const streamUrl = (item.urls && (item.urls.stream || item.urls.mp3 || item.urls.wav)) ||
      ("/api/aux/vault/" + encodeURIComponent(item.id) + "/download?fmt=mp3&inline=1");

    const wrap = document.createElement("div");
    wrap.className = "wave-player";

    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "play-btn play-btn-hero";
    btn.setAttribute("aria-label", "Play " + (item.title || "track"));
    btn.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 5.5v13l11-6.5-11-6.5z"/></svg><span>Play</span>';

    const body = document.createElement("div");
    body.className = "wave-body";

    const canvas = document.createElement("canvas");
    canvas.className = "wave-canvas";
    canvas.setAttribute("aria-label", "Waveform scrubber");

    const timeRow = document.createElement("div");
    timeRow.className = "wave-time-row";
    const curSpan = document.createElement("span");
    curSpan.textContent = "0:00";
    const durSpan = document.createElement("span");
    durSpan.textContent = formatTime(item.duration_secs || 0);
    timeRow.appendChild(curSpan);
    timeRow.appendChild(durSpan);

    const audio = document.createElement("audio");
    audio.preload = "metadata";
    App.attachMediaFallback(audio, streamUrl);
    App.registerAudio(audio);

    body.appendChild(canvas);
    body.appendChild(timeRow);
    wrap.appendChild(btn);
    wrap.appendChild(body);
    wrap.appendChild(audio);
    container.appendChild(wrap);

    const bars = hashBars((item.id || "") + (item.title || ""), 42);
    let rafId = 0;

    function updatePlayIcon(isPlaying) {
      btn.setAttribute("aria-label", (isPlaying ? "Pause " : "Play ") + (item.title || "track"));
      btn.innerHTML = isPlaying
        ? '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="6.5" y="5" width="4" height="14" rx="1"/><rect x="13.5" y="5" width="4" height="14" rx="1"/></svg><span>Pause</span>'
        : '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 5.5v13l11-6.5-11-6.5z"/></svg><span>Play</span>';
    }

    function paint(now) {
      const dur = Number.isFinite(audio.duration) && audio.duration > 0 ? audio.duration : (item.duration_secs || 0);
      const prog = dur > 0 ? Math.min(1, audio.currentTime / dur) : 0;
      curSpan.textContent = formatTime(audio.currentTime);
      if (dur > 0) durSpan.textContent = formatTime(dur);
      drawWaveform(canvas, bars, prog, !audio.paused, now || 0);
      if (!audio.paused) {
        rafId = requestAnimationFrame(paint);
      } else {
        rafId = 0;
      }
    }

    btn.addEventListener("click", () => {
      if (audio.paused) {
        App.pauseAllAudio(audio);
        audio.play().catch(() => {
          App.toast("Tap again to play audio!", "info");
        });
      } else {
        audio.pause();
      }
    });

    canvas.addEventListener("click", (e) => {
      const rect = canvas.getBoundingClientRect();
      const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left) / Math.max(1, rect.width)));
      const dur = Number.isFinite(audio.duration) && audio.duration > 0 ? audio.duration : 0;
      if (dur > 0) {
        audio.currentTime = ratio * dur;
        paint(performance.now());
      }
    });

    audio.addEventListener("play", () => {
      updatePlayIcon(true);
      startOrbBeatPulse();
      if (!rafId) rafId = requestAnimationFrame(paint);
    });
    audio.addEventListener("pause", () => {
      updatePlayIcon(false);
      stopOrbBeatPulse();
      paint(performance.now());
    });
    audio.addEventListener("ended", () => {
      updatePlayIcon(false);
      stopOrbBeatPulse();
      paint(performance.now());
    });
    audio.addEventListener("loadedmetadata", () => paint(0));

    window.setTimeout(() => paint(0), 20);
  }

  /* ========================
     SONG LAB COMPOSER
     ======================== */
  function selectMode(mode) {
    studioState.mode = mode || "vocal_song";
    document.querySelectorAll("#modePills .mode-pill").forEach((btn) => {
      const active = btn.getAttribute("data-mode") === studioState.mode;
      btn.classList.toggle("is-selected", active);
      btn.setAttribute("aria-checked", active ? "true" : "false");
    });
  }

  function selectDuration(secs) {
    const allowed = [15, 30, 60, 90];
    const n = Number(secs);
    studioState.durationSecs = allowed.indexOf(n) !== -1 ? n : 30;
    document.querySelectorAll("#durationPills .dur-pill").forEach((btn) => {
      const active = Number(btn.getAttribute("data-duration")) === studioState.durationSecs;
      btn.classList.toggle("is-selected", active);
      btn.setAttribute("aria-checked", active ? "true" : "false");
    });
  }

  function syncVibePills() {
    const val = String((document.getElementById("studioSoundsLike") || {}).value || "").toLowerCase();
    document.querySelectorAll("#vibePills .vibe-pill").forEach((btn) => {
      const v = String(btn.getAttribute("data-vibe") || "").toLowerCase();
      btn.classList.toggle("is-selected", Boolean(v && val.indexOf(v) !== -1));
    });
  }

  function prefillComposer(payload) {
    const p = payload || {};
    const soundsEl = document.getElementById("studioSoundsLike");
    const aboutEl = document.getElementById("studioAbout");
    const titleEl = document.getElementById("studioTitle");
    if (soundsEl && p.sounds_like) soundsEl.value = p.sounds_like;
    if (aboutEl && p.about) aboutEl.value = p.about;
    if (titleEl && p.title) titleEl.value = p.title;
    if (p.mode) selectMode(p.mode);
    if (p.duration_secs) selectDuration(p.duration_secs);
    syncVibePills();
  }

  function setRemixSource(item) {
    const banner = document.getElementById("remixBanner");
    const txt = document.getElementById("remixBannerText");
    if (!item) {
      studioState.remixOfId = "";
      studioState.remixOfTitle = "";
      if (banner) banner.classList.add("hidden");
      return;
    }
    studioState.remixOfId = String(item.id || "");
    studioState.remixOfTitle = String(item.title || "Track");
    if (txt) txt.textContent = "Remixing: " + studioState.remixOfTitle + " (tweak vibe or Co-Write Lyrics, then tap Make It!)";
    if (banner) banner.classList.remove("hidden");
  }

  function startRemixFromVault(item) {
    if (!item) return;
    setRemixSource(item);
    prefillComposer({
      sounds_like: item.sounds_like || "Arcade Synthwave",
      about: item.about || item.title || "epic remix",
      title: (item.title || "Track") + " (Remix)",
      mode: item.kind === "instrumental_beat" ? "instrumental_beat" : "vocal_song",
      duration_secs: [15, 30, 60, 90].indexOf(Math.round(Number(item.duration_secs || 30))) !== -1
        ? Math.round(Number(item.duration_secs || 30))
        : 30,
    });
    App.setTab("studio");
    const inp = document.getElementById("studioSoundsLike");
    if (inp) inp.focus();
    App.toast("Loaded into Song Lab for Remix! Tweak the vibe and tap Make It when ready.", "success");
  }

  async function handleCowriteLyrics() {
    const vibe = String((document.getElementById("studioSoundsLike") || {}).value || "").trim();
    const about = String((document.getElementById("studioAbout") || {}).value || "").trim();

    if (!vibe && !about) {
      App.toast("Pick a vibe or tell AUX what your song is about first!", "warn");
      return;
    }

    const panel = document.getElementById("lyricsPanel");
    const toggleBtn = document.getElementById("toggleLyricsBtn");
    const btn = document.getElementById("cowriteLyricsBtn");
    if (panel) panel.classList.remove("hidden");
    if (toggleBtn) toggleBtn.setAttribute("aria-expanded", "true");
    if (btn) {
      btn.disabled = true;
      btn.textContent = "Co-Writing...";
    }
    App.orbAction("thinking", "spark", "Co-writing lyrics...");

    const body = {
      about: about || "an epic MyCraft adventure",
      vibe: vibe || "Chiptune Boss",
    };
    if (studioState.remixOfId) body.remix_of_id = studioState.remixOfId;

    const res = await App.api("/api/aux/studio/cowrite-lyrics", {
      method: "POST",
      body,
    });

    if (btn) {
      btn.disabled = false;
      btn.textContent = "Co-Write Lyrics (gpt-6-luna)";
    }

    if (res.ok && res.data && res.data.lyrics) {
      const lyricsEl = document.getElementById("studioLyrics");
      const titleEl = document.getElementById("studioTitle");
      const metaEl = document.getElementById("lyricsMeta");
      if (lyricsEl) lyricsEl.value = res.data.lyrics;
      if (titleEl && !titleEl.value.trim() && res.data.title) titleEl.value = res.data.title;
      studioState.lastLyricsBpm = (res.data.bpm && Number.isFinite(Number(res.data.bpm))) ? Number(res.data.bpm) : null;
      if (metaEl) {
        const parts = [];
        if (res.data.source) parts.push("Co-written by: " + res.data.source);
        if (res.data.bpm) parts.push("Tempo: " + res.data.bpm + " BPM");
        if (res.data.remix_prompt) parts.push("Vibe twist: " + res.data.remix_prompt);
        metaEl.textContent = parts.join(" | ");
      }
      App.orbAction("success", "burst", "Lyrics ready!");
      App.toast("Fresh [Verse]/[Chorus] lyrics ready! Edit any line, then tap Make It!", "success");
    } else {
      const errMsg = (res.data && (res.data.message || res.data.error)) || "Could not co-write lyrics right now.";
      App.toast(errMsg, "warn");
      App.orbAction("idle", "flinch", "Ready to create");
    }
  }

  async function handleGenerateLyrics() {
    const soundsLike = String((document.getElementById("studioSoundsLike") || {}).value || "").trim();
    const about = String((document.getElementById("studioAbout") || {}).value || "").trim();
    const title = String((document.getElementById("studioTitle") || {}).value || "").trim();

    if (!soundsLike && !about) {
      App.toast("Pick a vibe or tell AUX what your song is about first!", "warn");
      return;
    }

    const panel = document.getElementById("lyricsPanel");
    const toggleBtn = document.getElementById("toggleLyricsBtn");
    const genBtn = document.getElementById("generateLyricsBtn");
    if (panel) panel.classList.remove("hidden");
    if (toggleBtn) toggleBtn.setAttribute("aria-expanded", "true");
    if (genBtn) {
      genBtn.disabled = true;
      genBtn.textContent = "Writing lyrics...";
    }

    const res = await App.api("/api/aux/studio/lyrics", {
      method: "POST",
      body: { sounds_like: soundsLike || "Chiptune Boss", about: about || "an epic adventure", title },
    });

    if (genBtn) {
      genBtn.disabled = false;
      genBtn.textContent = "Write Lyrics For Me";
    }

    if (res.ok && res.data) {
      const lyricsEl = document.getElementById("studioLyrics");
      const titleEl = document.getElementById("studioTitle");
      const metaEl = document.getElementById("lyricsMeta");
      if (lyricsEl) lyricsEl.value = res.data.lyrics || "";
      if (titleEl && !titleEl.value.trim() && res.data.title) titleEl.value = res.data.title;
      studioState.lastLyricsBpm = (res.data.bpm && Number.isFinite(Number(res.data.bpm))) ? Number(res.data.bpm) : null;
      if (metaEl) {
        const parts = [];
        if (res.data.bpm) parts.push("Tempo: " + res.data.bpm + " BPM");
        if (res.data.style_tags) parts.push("Vibe: " + res.data.style_tags);
        metaEl.textContent = parts.join(" | ");
      }
      App.toast("Lyrics ready! Feel free to tweak any line.", "success");
    } else {
      App.toast("Could not draft lyrics right now. You can still type your own!", "warn");
    }
  }

  function renderJobProgress(job) {
    const stageEl = document.getElementById("studioJobStage");
    if (!stageEl || !job) return;
    stageEl.classList.remove("hidden");

    const status = String(job.status || "QUEUED");
    const label = job.stage_label || STAGE_COPY[status] || "Working in the studio...";
    const pct = Math.max(8, Math.min(100, Number(job.progress_pct || (status === "READY" ? 100 : 25))));
    const curIdx = STAGE_ORDER.indexOf(status);

    const stepsHtml = STAGE_ORDER.map((st, idx) => {
      let cls = "stage-step";
      if (status === "READY" || (curIdx !== -1 && idx < curIdx)) cls += " is-done";
      else if (idx === curIdx || (status === "QUEUED" && idx === 0)) cls += " is-now";
      return '<span class="' + cls + '">' + App.esc(STAGE_COPY[st]) + "</span>";
    }).join("");

    const wolLine = job.wol_triggered
      ? '<p class="helper-note">Waking up the studio GPU rig automatically! Usually takes a minute.</p>'
      : "";

    const errLine = status === "FAILED"
      ? '<p class="gate-error">' + App.esc(job.error || "Something went wrong in the studio. Tap Make It! to try again.") + "</p>"
      : "";

    stageEl.innerHTML =
      '<div class="job-stage-top">' +
      '<span class="job-stage-label">' + App.esc(label) + "</span>" +
      '<span class="status-pill ' + (status === "FAILED" ? "status-blush" : "status-teal") + '">' + App.esc(pct + "%") + "</span>" +
      "</div>" +
      '<progress class="progress-meter" max="100" value="' + pct + '"></progress>' +
      '<div class="stage-steps">' + stepsHtml + "</div>" +
      wolLine +
      errLine;
  }

  async function openTrackInVaultMinecraft(vaultId) {
    if (!vaultId) return;
    App.setTab("vault");
    await loadVault();
    const found = App.state.vaultItems.find((v) => v.id === vaultId);
    if (!found || isVaultItemExpired(found)) {
      App.toast("That track is no longer active in your Vault.", "warn");
      return;
    }
    studioState.vaultKind = "all";
    studioState.vaultExpiringOnly = false;
    studioState.vaultPinnedOnly = false;
    studioState.vaultSort = "newest";
    studioState.vaultSearchQuery = "";
    const sortSel = document.getElementById("vaultSortSelect");
    if (sortSel) sortSel.value = "newest";
    studioState.mcOpenVaultCards[vaultId] = true;
    applyVaultFilters();
    const cardEl = document.querySelector('#vaultList [data-vault-id="' + CSS.escape(vaultId) + '"]');
    if (cardEl && cardEl.scrollIntoView) {
      cardEl.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  }

  async function openTrackInYoutubeVisualizer(vaultId) {
    if (!vaultId) return;
    await loadVault();
    const found = App.state.vaultItems.find((v) => v.id === vaultId);
    if (!found || isVaultItemExpired(found)) {
      App.toast("That track is no longer active in your Vault.", "warn");
      return;
    }
    App.setTab("youtube");
    if (App.modules.youtube && App.modules.youtube.openVisualizerForSong) {
      App.modules.youtube.openVisualizerForSong(vaultId, "", "16:9");
    }
  }

  function renderReadyResult(job) {
    const resultEl = document.getElementById("studioResultStage");
    if (!resultEl) return;
    // R17-B: Strictly use verified Vault item ID (NEVER fall back to job_<hex>!)
    const rawVaultId = String((job && job.vault_item && job.vault_item.id) || (job && job.vault_item_id) || "").trim();
    const validVaultId = rawVaultId && rawVaultId.indexOf("job_") !== 0 ? rawVaultId : "";
    const fallbackId = validVaultId || String((job && job.id) || "");

    const item = (job && job.vault_item) || {
      id: fallbackId,
      title: (job && job.title) || "Your New Track",
      duration_secs: studioState.durationSecs,
      urls: {
        stream: "/api/aux/vault/" + encodeURIComponent(fallbackId) + "/download?fmt=mp3&inline=1",
        mp3: "/api/aux/vault/" + encodeURIComponent(fallbackId) + "/download?fmt=mp3",
        wav: "/api/aux/vault/" + encodeURIComponent(fallbackId) + "/download?fmt=wav",
        minecraft_pack: "/api/aux/vault/" + encodeURIComponent(fallbackId) + "/minecraft-pack.zip",
        minecraft_bedrock_pack: "/api/aux/vault/" + encodeURIComponent(fallbackId) + "/minecraft-pack.mcpack",
      },
    };
    const safeName = String(item.title || item.id).replace(/[^a-zA-Z0-9_-]+/g, "-").slice(0, 48) || "track";

    resultEl.classList.remove("hidden");
    resultEl.innerHTML =
      '<div class="card-head-row">' +
      '<div><span class="status-pill status-teal">Ready!</span>' +
      '<h3 class="vault-title">' + App.esc(item.title || "Your New Creation") + "</h3></div>" +
      '<button type="button" id="jumpVaultFromResultBtn" class="btn btn-primary btn-sm">Open in My Vault</button>' +
      "</div>" +
      '<div id="studioPreviewWaveMount"></div>' +
      '<div id="studioNextStepBridge" class="result-next-steps"></div>' +
      '<div class="vault-actions-row">' +
      '<button type="button" class="btn btn-ghost btn-sm" data-dl-url="' + App.esc(App.safeUrl(item.urls && item.urls.mp3)) + '" data-dl-name="' + App.esc(safeName + ".mp3") + '">Download MP3</button>' +
      '<button type="button" class="btn btn-ghost btn-sm" data-dl-url="' + App.esc(App.safeUrl(item.urls && item.urls.wav)) + '" data-dl-name="' + App.esc(safeName + ".wav") + '">Download WAV</button>' +
      (validVaultId ? '<button type="button" class="btn btn-ghost btn-sm" data-open-loop="' + App.esc(validVaultId) + '">Loop Workbench</button>' : "") +
      "</div>";

    const waveMount = document.getElementById("studioPreviewWaveMount");
    if (waveMount) mountWaveformPlayer(waveMount, item);

    // R17-B: Post-Song Celebration Next-Step Bridge (pure DOM textContent, bound strictly to validVaultId!)
    const bridge = document.getElementById("studioNextStepBridge");
    if (bridge) {
      bridge.textContent = "";
      if (validVaultId) {
        const mcBtn = document.createElement("button");
        mcBtn.type = "button";
        mcBtn.className = "btn btn-teal";
        mcBtn.setAttribute("data-bridge-mc", validVaultId);
        mcBtn.textContent = "Put in Minecraft";
        mcBtn.addEventListener("click", () => openTrackInVaultMinecraft(validVaultId));

        const ytBtn = document.createElement("button");
        ytBtn.type = "button";
        ytBtn.className = "btn btn-primary";
        ytBtn.setAttribute("data-bridge-yt", validVaultId);
        ytBtn.textContent = "Use in YouTube Video";
        ytBtn.addEventListener("click", () => openTrackInYoutubeVisualizer(validVaultId));

        bridge.appendChild(mcBtn);
        bridge.appendChild(ytBtn);
      } else {
        bridge.classList.add("hidden");
      }
    }

    const jumpBtn = document.getElementById("jumpVaultFromResultBtn");
    if (jumpBtn) {
      jumpBtn.addEventListener("click", () => App.setTab("vault"));
    }
  }

  function stopPolling() {
    if (studioState.pollTimer) {
      window.clearTimeout(studioState.pollTimer);
      studioState.pollTimer = 0;
    }
  }

  async function pollStudioJob(jobId) {
    stopPolling();
    studioState.activeJobId = jobId;
    const res = await App.api("/api/aux/studio/jobs/" + encodeURIComponent(jobId));
    if (!res.ok || !res.data || !res.data.job) {
      studioState.pollTimer = window.setTimeout(() => pollStudioJob(jobId), 3000);
      return;
    }

    const job = res.data.job;
    renderJobProgress(job);

    if (job.status === "READY") {
      studioState.activeJobId = "";
      const makeBtn = document.getElementById("makeMusicBtn");
      if (makeBtn) makeBtn.disabled = false;
      App.orbAction("success", "boom", "Track ready!");
      App.toast("Awesome! Your track is ready!", "success");
      renderReadyResult(job);
      loadVault();
      return;
    }

    if (job.status === "FAILED") {
      studioState.activeJobId = "";
      const makeBtn = document.getElementById("makeMusicBtn");
      if (makeBtn) makeBtn.disabled = false;
      App.orbAction("idle", "flinch", "Ready to create");
      return;
    }

    App.orbAction("acting", "", job.stage_label || "Making music...");
    studioState.pollTimer = window.setTimeout(() => pollStudioJob(jobId), 2500);
  }

  async function handleMakeMusic(e) {
    e.preventDefault();
    const soundsLike = String((document.getElementById("studioSoundsLike") || {}).value || "").trim();
    const about = String((document.getElementById("studioAbout") || {}).value || "").trim();
    const title = String((document.getElementById("studioTitle") || {}).value || "").trim();
    const lyrics = String((document.getElementById("studioLyrics") || {}).value || "").trim();
    const projectId = String((document.getElementById("studioProjectSelect") || {}).value || "").trim();

    if (!soundsLike && !about) {
      App.toast("Pick a vibe or describe what your creation is about!", "warn");
      return;
    }

    const makeBtn = document.getElementById("makeMusicBtn");
    if (makeBtn) makeBtn.disabled = true;
    const resultEl = document.getElementById("studioResultStage");
    if (resultEl) resultEl.classList.add("hidden");

    const payload = {
      sounds_like: soundsLike || "Chiptune Boss",
      about: about || "an epic adventure",
      mode: studioState.mode,
      duration_secs: studioState.durationSecs,
    };
    if (title) payload.title = title;
    if (lyrics) payload.lyrics = lyrics;
    if (projectId) payload.project_id = projectId;

    App.orbAction("acting", "whirl", "Starting studio...");
    const res = await App.api("/api/aux/studio/music", {
      method: "POST",
      body: payload,
    });

    if (res.ok && res.data && res.data.job) {
      renderJobProgress(res.data.job);
      pollStudioJob(res.data.job.id);
    } else {
      if (makeBtn) makeBtn.disabled = false;
      const errMsg = (res.data && (res.data.message || res.data.error)) || "Could not start the studio right now.";
      App.toast(errMsg, "error");
      App.orbAction("idle", "flinch", "Ready to create");
    }
  }

  async function resumeActiveAudioJobs() {
    const res = await App.api("/api/aux/studio/jobs");
    if (!res.ok || !res.data || !Array.isArray(res.data.jobs)) return;
    const active = res.data.jobs.find((j) =>
      j.kind !== "thumbnail" &&
      j.kind !== "visualizer_16x9" &&
      j.kind !== "visualizer_9x16" &&
      ["QUEUED", "WAKING_GPU", "GENERATING", "MASTERING"].indexOf(j.status) !== -1
    );
    if (active) {
      renderJobProgress(active);
      pollStudioJob(active.id);
    }
  }

  /* ========================
     MY VAULT (10-DAY LOCKER + R12-D QUICK-SEARCH & FILTERS)
     ======================== */
  const EXPIRING_3D_SECS = 3 * 86400;

  function isVaultItemExpired(item) {
    if (!item) return false;
    if (item.expired === true) return true;
    if (item.seconds_remaining != null && Number.isFinite(Number(item.seconds_remaining))) {
      return Number(item.seconds_remaining) <= 0;
    }
    return false;
  }

  function isVaultItemExpiringSoon3d(item) {
    if (!item || item.pinned === true || isVaultItemExpired(item)) return false;
    if (item.seconds_remaining != null && Number.isFinite(Number(item.seconds_remaining))) {
      const secs = Number(item.seconds_remaining);
      return secs > 0 && secs <= EXPIRING_3D_SECS;
    }
    return false;
  }

  function isVideoVaultItem(item) {
    if (!item) return false;
    const kind = String(item.kind || "").toLowerCase();
    const cat = String(item.category || "").toLowerCase();
    if (cat === "video" || cat === "video_clip" || kind === "video_clip" || kind === "visualizer_16x9" || kind === "visualizer_9x16") return true;
    const urls = item.urls || {};
    if (urls.mp4 || urls.shorts_mp4 || urls.video) return true;
    if (item.has_mp4 || item.has_shorts_mp4) return true;
    const fmts = Array.isArray(item.formats) ? item.formats : [];
    return fmts.some((f) => {
      const s = String(f || "").toLowerCase();
      return s === "mp4" || s === "shorts_mp4";
    });
  }

  function isLoopVaultItem(item) {
    if (!item || isPackIconVaultItem(item) || isThumbnailVaultItem(item)) return false;
    const kind = String(item.kind || "").toLowerCase();
    const srcAct = String(item.source_action || item.source_kind || "").toLowerCase();
    if (kind === "loop" || kind === "seamless_loop" || srcAct === "loop") return true;
    if (/\bseamless\s+loop\b/i.test(String(item.about || ""))) return true;
    if (/\bloop\b/i.test(String(item.title || ""))) return true;
    return false;
  }

  function isVoiceFxVaultItem(item) {
    if (!item || isPackIconVaultItem(item) || isThumbnailVaultItem(item)) return false;
    const kind = String(item.kind || "").toLowerCase();
    const cat = String(item.category || "").toLowerCase();
    const srcAct = String(item.source_action || item.source_kind || "").toLowerCase();
    if (
      kind === "voice" ||
      kind === "voice_intro" ||
      kind === "voice_fx" ||
      kind === "voice_over" ||
      cat === "voice" ||
      cat === "voice_over" ||
      srcAct === "voice_fx"
    ) {
      return true;
    }
    if (/\bvoice\s+fx\b/i.test(String(item.about || ""))) return true;
    return false;
  }

  function matchesVaultCategory(item, kindFilter) {
    const f = String(kindFilter || "all").toLowerCase();
    if (f === "all") return true;
    const kind = String(item.kind || "").toLowerCase();
    const cat = String(item.category || "").toLowerCase();
    if (f === "pack_icons" || f === "pack_icon") return isPackIconVaultItem(item);
    if (f === "covers" || f === "thumbnail") return !isPackIconVaultItem(item) && isThumbnailVaultItem(item);
    if (f === "videos" || f === "video") return isVideoVaultItem(item);
    if (f === "loops" || f === "loop") return isLoopVaultItem(item);
    if (f === "voice_fx" || f === "voice") return isVoiceFxVaultItem(item);
    if (f === "sfx") return kind === "sfx" || cat === "sfx";
    if (f === "songs" || f === "music") {
      if (isPackIconVaultItem(item) || isThumbnailVaultItem(item)) return false;
      if (cat === "video_clip" || kind === "video_clip" || cat === "video" || kind === "video") return false;
      if (kind === "sfx" || cat === "sfx") return false;
      if (isVoiceFxVaultItem(item) || isLoopVaultItem(item)) return false;
      return true;
    }
    return true;
  }

  function expiringSortKey(item) {
    // CRITICAL (vault.py:321): pinned keepers >10d have numeric seconds_remaining === 0 -> MUST sort last (+Infinity)!
    if (!item || item.pinned === true) return Infinity;
    if (
      item.seconds_remaining === null ||
      item.seconds_remaining === undefined ||
      item.seconds_remaining === ""
    ) {
      return Infinity;
    }
    const secs = Number(item.seconds_remaining);
    if (!Number.isFinite(secs)) return Infinity;
    return secs;
  }

  function sortVaultItems(items, sortMode) {
    const list = Array.isArray(items) ? items.slice() : [];
    const mode = String(sortMode || "newest");
    if (mode === "pinned_first") {
      return typeof App.sortPinnedFirst === "function" ? App.sortPinnedFirst(list) : list;
    }
    if (mode === "expiring_soon") {
      return list
        .map((item, idx) => ({ item, idx, key: expiringSortKey(item) }))
        .sort((a, b) => {
          if (a.key !== b.key) return a.key - b.key;
          return a.idx - b.idx;
        })
        .map((x) => x.item);
    }
    return list;
  }

  function filterVaultItems(items, opts) {
    const list = Array.isArray(items) ? items : [];
    const options = opts || {};
    const kind = options.kind || "all";
    const expiringOnly = Boolean(options.expiringOnly);
    const pinnedOnly = Boolean(options.pinnedOnly);
    const query = String(options.query || "").trim().toLowerCase();
    return list.filter((item) => {
      if (!matchesVaultCategory(item, kind)) return false;
      if (pinnedOnly && item.pinned !== true) return false;
      if (expiringOnly && !isVaultItemExpiringSoon3d(item)) return false;
      if (query) {
        const hay = [item.title, item.about, item.sounds_like, item.kind, item.category]
          .filter(Boolean)
          .join(" ")
          .toLowerCase();
        if (hay.indexOf(query) === -1) return false;
      }
      return true;
    });
  }

  function formatCountdown(item) {
    if (item && item.pinned === true) {
      return { text: "Kept (Pinned)", soon: false, expired: false, pinned: true };
    }
    if (isVaultItemExpired(item)) {
      return { text: "Expired", soon: false, expired: true, pinned: false };
    }
    const secs = Number(item.seconds_remaining || 0);
    const days = typeof item.days_remaining === "number" ? item.days_remaining : Math.floor(secs / 86400);
    const soon = Boolean(item.expiring_soon) || isVaultItemExpiringSoon3d(item) || days < 2;
    let text = "";
    if (days >= 1) {
      text = days + "d left";
    } else if (secs > 3600) {
      text = Math.max(1, Math.floor(secs / 3600)) + "h left";
    } else {
      text = "Expiring soon";
    }
    return { text: soon ? text + " - save soon!" : text, soon, expired: false, pinned: false };
  }

  function categoryBadge(item) {
    const kind = String(item.kind || item.category || "").toLowerCase();
    if (kind === "pack_icon" || String(item.category || "").toLowerCase() === "pack_icon") return "Pack Icon (256x256)";
    if (kind === "thumbnail" || kind === "overlay_thumb") return "Thumbnail";
    if (kind === "sfx") return "Sound Effect";
    if (isLoopVaultItem(item)) return "Seamless Loop";
    if (kind === "video_clip" || String(item.category || "").toLowerCase() === "video_clip") return "Video Clip";
    if (kind === "voice_over" || String(item.category || "").toLowerCase() === "voice_over") return "Voice-Over";
    if (kind === "voice_fx" || String(item.source_action || "").toLowerCase() === "voice_fx") return "Voice FX";
    if (kind === "voice" || kind === "voice_intro") return "Voice Intro";
    if (kind === "instrumental_beat") return "Background Beat";
    return "Song";
  }

  const VAULT_CHIP_LABELS = {
    all: "All",
    songs: "Songs",
    loops: "Loops",
    voice_fx: "Voice FX",
    sfx: "Sound Effects",
    covers: "Covers",
    pack_icons: "Pack Icons",
    videos: "Videos",
  };

  function updateVaultChipCounts(allItems) {
    const items = Array.isArray(allItems) ? allItems : [];
    const query = studioState.vaultSearchQuery || "";
    const expiringOnly = Boolean(studioState.vaultExpiringOnly);
    const pinnedOnly = Boolean(studioState.vaultPinnedOnly);

    const bar = document.getElementById("vaultFilterBar");
    if (bar) {
      bar.querySelectorAll(".filter-chip[data-kind]").forEach((chip) => {
        const kind = chip.getAttribute("data-kind") || "all";
        const baseLabel = VAULT_CHIP_LABELS[kind] || kind;
        const count = filterVaultItems(items, { kind, expiringOnly, pinnedOnly, query }).length;
        chip.textContent = baseLabel + " (" + count + ")";
      });
    }

    const pinBtn = document.getElementById("vaultPinnedOnlyBtn");
    if (pinBtn) {
      const pinCount = filterVaultItems(items, {
        kind: studioState.vaultKind || "all",
        pinnedOnly: true,
        query,
      }).length;
      pinBtn.textContent = "Pinned (" + pinCount + ")";
      pinBtn.classList.toggle("is-active", pinnedOnly);
      pinBtn.setAttribute("aria-pressed", pinnedOnly ? "true" : "false");
    }

    const expBtn = document.getElementById("vaultExpiringSoonBtn");
    if (expBtn) {
      const expCount = filterVaultItems(items, {
        kind: studioState.vaultKind || "all",
        expiringOnly: true,
        query,
      }).length;
      expBtn.textContent = "Expiring Soon (<3d) (" + expCount + ")";
      expBtn.classList.toggle("is-active", expiringOnly);
      expBtn.setAttribute("aria-pressed", expiringOnly ? "true" : "false");
    }

    const filtersToggle = document.getElementById("vaultFiltersToggleBtn");
    if (filtersToggle) {
      const activeCount = (studioState.vaultKind !== "all" ? 1 : 0) +
        (studioState.vaultExpiringOnly ? 1 : 0) +
        (studioState.vaultPinnedOnly ? 1 : 0) +
        (studioState.vaultSort !== "newest" ? 1 : 0);
      filtersToggle.textContent = activeCount ? ("Filters (" + activeCount + ")") : "Filters";
      filtersToggle.classList.toggle("is-active", activeCount > 0 || studioState.vaultFiltersOpen);
    }

    // R20-C: Conditional <72h Expiring Soon Strip (strictly hidden when 0 items!)
    const expStrip = document.getElementById("vaultExpiringStrip");
    const expStripTxt = document.getElementById("vaultExpiringStripText");
    if (expStrip && expStripTxt) {
      const expiringTotal = items.filter(isVaultItemExpiringSoon3d).length;
      expStrip.classList.toggle("hidden", expiringTotal === 0);
      if (expiringTotal > 0) {
        expStripTxt.textContent = expiringTotal === 1
          ? "1 creation expires in under 3 days!"
          : (expiringTotal + " creations expire in under 3 days!");
      } else {
        expStripTxt.textContent = "";
      }
    }
  }

  /* ========================
     R14-A: COLLAPSIBLE VAULT FILTERS & SINGLE-ACTIVE STUDIO TOOLS BAR
     ======================== */
  const STUDIO_TOOL_TITLES = {
    milestonesCard: "Creator Badges",
    soundboardCard: "9-Pad Live Soundboard",
    mixIntroCard: "Mix Channel Intro",
    sfxPackCard: "3-SFX Minecraft Pack",
    packIconCard: "Minecraft Pack Icon Cropper (256x256)",
    albumPackCard: "Soundtrack Album Pack Builder",
  };

  function toggleVaultFiltersDrawer(force) {
    const next = typeof force === "boolean" ? force : !studioState.vaultFiltersOpen;
    studioState.vaultFiltersOpen = next;
    const drawer = document.getElementById("vaultFiltersDrawer");
    const btn = document.getElementById("vaultFiltersToggleBtn");
    if (drawer) drawer.classList.toggle("hidden", !next);
    if (btn) {
      btn.setAttribute("aria-expanded", next ? "true" : "false");
      const activeCount = (studioState.vaultKind !== "all" ? 1 : 0) +
        (studioState.vaultExpiringOnly ? 1 : 0) +
        (studioState.vaultPinnedOnly ? 1 : 0) +
        (studioState.vaultSort !== "newest" ? 1 : 0);
      btn.classList.toggle("is-active", next || activeCount > 0);
    }
  }

  function closeStudioTool() {
    if (studioState.activeStudioTool === "soundboardCard") {
      stopAllSoundboardPads();
    }
    studioState.activeStudioTool = "";
    syncStudioToolsUi();
  }

  function openStudioTool(toolId) {
    if (!toolId || !STUDIO_TOOL_TITLES[toolId]) {
      closeStudioTool();
      return;
    }
    if (studioState.activeStudioTool === "soundboardCard" && toolId !== "soundboardCard") {
      stopAllSoundboardPads();
    }
    if (studioState.activeStudioTool === toolId) {
      closeStudioTool();
      return;
    }
    studioState.studioToolsMenuOpen = true;
    studioState.activeStudioTool = toolId;
    syncStudioToolsUi();
    if (toolId === "packIconCard") {
      drawPackIconCanvas();
    }
  }

  function toggleStudioToolsMenu(force) {
    const next = typeof force === "boolean" ? force : !studioState.studioToolsMenuOpen;
    if (!next && studioState.activeStudioTool === "soundboardCard") {
      stopAllSoundboardPads();
    }
    studioState.studioToolsMenuOpen = next;
    if (!next) {
      studioState.activeStudioTool = "";
    }
    syncStudioToolsUi();
  }

  function syncStudioToolsUi() {
    const menuBtn = document.getElementById("vaultStudioToolsToggleBtn");
    const drawer = document.getElementById("vaultStudioToolsDrawer");
    const activeBar = document.getElementById("vaultActiveToolBar");
    const activeLbl = document.getElementById("vaultActiveToolLabel");

    if (drawer) drawer.classList.toggle("hidden", !studioState.studioToolsMenuOpen);
    if (menuBtn) {
      menuBtn.setAttribute("aria-expanded", studioState.studioToolsMenuOpen ? "true" : "false");
      menuBtn.textContent = studioState.studioToolsMenuOpen ? "Hide tools" : "Studio tools";
    }

    const activeId = studioState.studioToolsMenuOpen ? studioState.activeStudioTool : "";
    if (activeBar) activeBar.classList.toggle("hidden", !activeId);
    if (activeLbl) activeLbl.textContent = STUDIO_TOOL_TITLES[activeId] || "Studio Tool";

    document.querySelectorAll(".studio-tool-btn[data-studio-tool]").forEach((btn) => {
      const tid = btn.getAttribute("data-studio-tool") || "";
      const isOpen = tid === activeId;
      btn.classList.toggle("is-active", isOpen);
      btn.setAttribute("aria-expanded", isOpen ? "true" : "false");
    });

    Object.keys(STUDIO_TOOL_TITLES).forEach((tid) => {
      const panel = document.getElementById(tid);
      if (panel) panel.classList.toggle("hidden", tid !== activeId);
    });
  }

  async function handleVaultPinClick(id, btn) {
    if (!id) return;
    if (btn) btn.disabled = true;
    const res = await App.api("/api/aux/vault/" + encodeURIComponent(id) + "/pin", {
      method: "POST",
      body: {},
    });
    if (btn) btn.disabled = false;
    if (res.ok) {
      App.orbAction("success", "spark", "Kept forever!");
      App.toast("Pinned! This favorite stays safe past the 10-day timer.", "success");
      loadVault();
    } else if (res.status === 409 && res.data && res.data.error === "pin_limit_reached") {
      App.toast(res.data.message || ("You already pinned " + studioState.maxPins + "/" + studioState.maxPins + " favorites! Unpin one first to pin another."), "warn");
    } else {
      App.toast((res.data && (res.data.message || res.data.error)) || "Could not pin that item right now.", "error");
    }
  }

  async function handleVaultUnpinClick(id, btn) {
    if (!id) return;
    if (studioState.unpinArmedId !== id) {
      studioState.unpinArmedId = id;
      window.clearTimeout(studioState.unpinArmTimer);
      studioState.unpinArmTimer = window.setTimeout(() => {
        studioState.unpinArmedId = "";
        applyVaultFilters();
      }, 4500);
      applyVaultFilters();
      return;
    }
    studioState.unpinArmedId = "";
    window.clearTimeout(studioState.unpinArmTimer);
    if (btn) btn.disabled = true;
    const res = await App.api("/api/aux/vault/" + encodeURIComponent(id) + "/unpin", {
      method: "POST",
      body: { confirm: true },
    });
    if (btn) btn.disabled = false;
    if (res.ok) {
      App.toast("Unpinned! You still have a fresh 10 days to download it.", "info");
      loadVault();
    } else {
      App.toast((res.data && (res.data.message || res.data.error)) || "Could not unpin that item right now.", "error");
    }
  }

  function applyVaultFilters() {
    const allItems = Array.isArray(App.state.vaultItems) ? App.state.vaultItems : [];
    updateVaultChipCounts(allItems);
    const filtered = sortVaultItems(
      filterVaultItems(allItems, {
        kind: studioState.vaultKind,
        expiringOnly: studioState.vaultExpiringOnly,
        pinnedOnly: studioState.vaultPinnedOnly,
        query: studioState.vaultSearchQuery,
      }),
      studioState.vaultSort
    );
    const isFiltered = studioState.vaultKind !== "all" ||
      studioState.vaultExpiringOnly ||
      studioState.vaultPinnedOnly ||
      Boolean(studioState.vaultSearchQuery.trim());
    const summaryPill = document.getElementById("vaultSummaryPill");
    if (summaryPill) {
      summaryPill.classList.toggle("hidden", allItems.length === 0);
      if (isFiltered) {
        summaryPill.textContent = filtered.length + " of " + allItems.length + (allItems.length === 1 ? " item" : " items");
      } else {
        summaryPill.textContent = allItems.length + (allItems.length === 1 ? " item" : " items");
      }
    }

    // R30 Human UX Pass 5: hide redundant empty Vault search/filter controls & 0/5 pinned pill when empty
    const searchInp = document.getElementById("vaultSearchInput");
    const filtersBtn = document.getElementById("vaultFiltersToggleBtn");
    const isEmpty = allItems.length === 0;
    if (searchInp) searchInp.classList.toggle("hidden", isEmpty);
    if (filtersBtn) filtersBtn.classList.toggle("hidden", isEmpty);
    if (isEmpty && studioState.vaultFiltersOpen) {
      toggleVaultFiltersDrawer(false);
    }
    const pinnedPill = document.getElementById("vaultPinnedPill");
    if (pinnedPill) {
      const livePinned = allItems.filter((v) => v && v.pinned === true).length;
      pinnedPill.classList.toggle("hidden", isEmpty || livePinned === 0);
    }
    renderVault(filtered, allItems.length);
  }

  async function loadVault() {
    const res = await App.api("/api/aux/vault");
    if (!res.ok || !res.data) return;

    if (Array.isArray(res.data.disc_slots) && res.data.disc_slots.length) {
      studioState.discSlots = res.data.disc_slots;
    }
    if (Array.isArray(res.data.sfx_slots) && res.data.sfx_slots.length) {
      studioState.sfxSlots = res.data.sfx_slots;
    }

    const items = Array.isArray(res.data.items) ? res.data.items : [];
    App.state.vaultItems = items;
    studioState.maxPins = Number(res.data.max_pins || 5);
    studioState.pinnedCount = res.data.pinned_count != null
      ? Number(res.data.pinned_count)
      : items.filter((v) => v && v.pinned === true).length;
    const pinnedPill = document.getElementById("vaultPinnedPill");
    if (pinnedPill) {
      pinnedPill.textContent = "Pinned " + studioState.pinnedCount + "/" + studioState.maxPins;
      pinnedPill.classList.toggle("hidden", items.length === 0 || studioState.pinnedCount === 0);
    }
    const navCount = document.getElementById("vaultNavCount");
    if (navCount) {
      navCount.textContent = String(items.length);
      navCount.classList.toggle("hidden", items.length === 0);
    }
    syncVaultTools();
    if (App.modules.youtube && App.modules.youtube.syncVisualizerSelects) {
      App.modules.youtube.syncVisualizerSelects();
    }
    if (App.modules.clips && App.modules.clips.syncVaultMedia) {
      App.modules.clips.syncVaultMedia();
    }

    applyVaultFilters();
  }

  function renderVault(items, totalCount) {
    const list = document.getElementById("vaultList");
    if (!list) return;
    const total = typeof totalCount === "number" ? totalCount : items.length;

    if (!items.length) {
      list.textContent = "";
      const empty = document.createElement("div");
      empty.className = "empty-state";
      const h = document.createElement("h3");
      h.className = "empty-title";
      const p = document.createElement("p");
      p.className = "muted-copy";
      const actions = document.createElement("div");
      actions.className = "empty-actions";

      if (total > 0) {
        if (studioState.vaultPinnedOnly) {
          h.textContent = "No pinned favorites match right now!";
          p.textContent = "Pin your favorite songs or covers to keep them past the 10-day timer, or view everything in your Vault.";
        } else {
          h.textContent = "No Vault items match that filter!";
          p.textContent = "Try another category chip, clear your search, or show all items.";
        }
        const resetBtn = document.createElement("button");
        resetBtn.type = "button";
        resetBtn.className = "btn btn-teal";
        resetBtn.setAttribute("data-reset-vault-filters", "1");
        resetBtn.textContent = "Show All Items";
        resetBtn.addEventListener("click", () => {
          studioState.vaultKind = "all";
          studioState.vaultExpiringOnly = false;
          studioState.vaultPinnedOnly = false;
          studioState.vaultSort = "newest";
          studioState.vaultSearchQuery = "";
          const sInp = document.getElementById("vaultSearchInput");
          if (sInp) sInp.value = "";
          const sortSel = document.getElementById("vaultSortSelect");
          if (sortSel) sortSel.value = "newest";
          const expBtn = document.getElementById("vaultExpiringSoonBtn");
          if (expBtn) {
            expBtn.classList.remove("is-active");
            expBtn.setAttribute("aria-pressed", "false");
          }
          const pinBtn = document.getElementById("vaultPinnedOnlyBtn");
          if (pinBtn) {
            pinBtn.classList.remove("is-active");
            pinBtn.setAttribute("aria-pressed", "false");
          }
          const bar = document.getElementById("vaultFilterBar");
          if (bar) {
            bar.querySelectorAll(".filter-chip").forEach((c) => {
              c.classList.toggle("is-active", c.getAttribute("data-kind") === "all");
            });
          }
          applyVaultFilters();
        });
        actions.appendChild(resetBtn);
      } else {
        h.textContent = "Your Vault is ready for your first creation!";
        p.textContent = "Make a custom song, beat, sound effect, or 16:9 YouTube thumbnail and it will show up right here for 10 days.";
        const songBtn = document.createElement("button");
        songBtn.type = "button";
        songBtn.className = "btn btn-primary";
        songBtn.setAttribute("data-jump-tab", "studio");
        songBtn.textContent = "Make a Song in Song Lab";
        const thumbBtn = document.createElement("button");
        thumbBtn.type = "button";
        thumbBtn.className = "btn btn-teal";
        thumbBtn.setAttribute("data-jump-tab", "youtube");
        thumbBtn.textContent = "Make a 16:9 Thumbnail";
        actions.appendChild(songBtn);
        actions.appendChild(thumbBtn);
      }

      empty.appendChild(h);
      empty.appendChild(p);
      empty.appendChild(actions);
      list.appendChild(empty);
      return;
    }

    list.textContent = "";
    items.forEach((item) => {
      const card = document.createElement("article");
      const isPinned = item.pinned === true;
      card.className = "card vault-card" + (isPinned ? " is-pinned" : "");
      card.setAttribute("data-vault-id", item.id);
      if (isPinned) card.setAttribute("data-pinned", "1");

      const isPackIcon = isPackIconVaultItem(item);
      const isThumb = !isPackIcon && isThumbnailVaultItem(item);
      const cd = formatCountdown(item);
      const urls = item.urls || {};

      const head = document.createElement("div");
      head.className = "vault-card-head";

      const titleBlock = document.createElement("div");
      titleBlock.className = "vault-title-block";

      if (studioState.renameItemId === item.id) {
        titleBlock.innerHTML =
          '<form class="rename-inline" data-rename-form="' + App.esc(item.id) + '">' +
          '<input type="text" class="text-input" value="' + App.esc(item.title || "") + '" maxlength="100" aria-label="New name">' +
          '<button type="submit" class="btn btn-teal btn-sm">Save</button>' +
          '<button type="button" class="btn btn-ghost btn-sm" data-rename-cancel="1">Cancel</button>' +
          "</form>";
      } else {
        titleBlock.innerHTML =
          '<span class="status-pill status-purple">' + App.esc(categoryBadge(item)) + "</span>" +
          '<h3 class="vault-title">' + App.esc(item.title || "Untitled Creation") + "</h3>" +
          (item.sounds_like || item.about
            ? '<p class="helper-note">' + App.esc([item.sounds_like, item.about].filter(Boolean).join(" | ")) + "</p>"
            : "");
      }

      const badges = document.createElement("div");
      badges.className = "vault-badges";
      const cdPill = document.createElement("span");
      cdPill.className = "status-pill " + (cd.expired ? "status-blush" : (cd.soon ? "status-amber" : "status-teal"));
      cdPill.textContent = cd.text;
      badges.appendChild(cdPill);

      // R25-D: Calm Header Quick-Pin / Kept Toggle Pill (preserves 4-action row & 2-tap unpin confirm)
      if (!cd.expired) {
        const unpinArmed = studioState.unpinArmedId === item.id;
        const quickPinBtn = document.createElement("button");
        quickPinBtn.type = "button";
        quickPinBtn.className = "vault-pin-pill" + (isPinned ? " is-kept" : "") + (unpinArmed ? " is-armed" : "");
        quickPinBtn.setAttribute("data-quick-pin", "1");
        if (isPinned) {
          quickPinBtn.setAttribute("data-vault-unpin", item.id);
          quickPinBtn.setAttribute("aria-pressed", "true");
          quickPinBtn.textContent = unpinArmed ? "Tap Again to Unpin (10d left)" : "Kept";
          quickPinBtn.title = unpinArmed
            ? "Tap again to unpin and start a fresh 10-day timer."
            : "Kept forever! Tap twice to unpin.";
          quickPinBtn.addEventListener("click", (e) => {
            e.stopPropagation();
            handleVaultUnpinClick(item.id, quickPinBtn);
          });
        } else {
          quickPinBtn.setAttribute("data-vault-pin", item.id);
          quickPinBtn.setAttribute("aria-pressed", "false");
          quickPinBtn.textContent = "Pin";
          quickPinBtn.title = "Pin to keep forever (up to " + studioState.maxPins + " favorites).";
          quickPinBtn.addEventListener("click", (e) => {
            e.stopPropagation();
            handleVaultPinClick(item.id, quickPinBtn);
          });
        }
        badges.appendChild(quickPinBtn);
      }

      head.appendChild(titleBlock);
      head.appendChild(badges);
      card.appendChild(head);

      // Media area: waveform player OR 16:9 thumbnail preview OR 256x256 pack icon preview
      const mediaSlot = document.createElement("div");
      if (isPackIcon) {
        const img = document.createElement("img");
        img.className = "pack-icon-thumb-img";
        img.alt = item.title || "Minecraft Pack Icon";
        const imgUrl = urls.stream || urls.png || ("/api/aux/vault/" + encodeURIComponent(item.id) + "/download?fmt=png&inline=1");
        App.attachMediaFallback(img, imgUrl);
        mediaSlot.appendChild(img);
      } else if (isThumb) {
        const previewBtn = document.createElement("button");
        previewBtn.type = "button";
        previewBtn.className = "thumb-preview-btn";
        previewBtn.setAttribute("aria-label", "Preview " + (item.title || "thumbnail"));
        const img = document.createElement("img");
        img.className = "thumb-preview-img";
        img.alt = item.title || "YouTube Thumbnail";
        const imgUrl = urls.stream || urls.png || ("/api/aux/vault/" + encodeURIComponent(item.id) + "/download?fmt=png&inline=1");
        App.attachMediaFallback(img, imgUrl);
        previewBtn.appendChild(img);
        previewBtn.addEventListener("click", () => App.openLightbox(imgUrl, item.title || "16:9 Thumbnail"));
        mediaSlot.appendChild(previewBtn);
      } else {
        mountWaveformPlayer(mediaSlot, item);
      }
      card.appendChild(mediaSlot);

      // R14-B: Calm 4-Action Vault Cards + Persistent More & Minecraft Drawers
      const safeName = String(item.title || item.id).replace(/[^a-zA-Z0-9_-]+/g, "-").slice(0, 48) || "aux-item";
      const armed = studioState.deleteArmedId === item.id;
      const moreOpen = Boolean(studioState.expandedVaultCards[item.id]);
      const mcOpen = Boolean(studioState.mcOpenVaultCards[item.id]);

      function buildProjectSelectEl() {
        const sel = document.createElement("select");
        sel.className = "select-input vault-link-select";
        sel.setAttribute("data-vault-link", item.id);
        sel.setAttribute("aria-label", "Link to YouTube video");
        const noneOpt = document.createElement("option");
        noneOpt.value = "";
        noneOpt.textContent = "Link to a YouTube video...";
        sel.appendChild(noneOpt);
        App.state.projects.forEach((p) => {
          const opt = document.createElement("option");
          opt.value = p.id;
          opt.textContent = p.title || p.id;
          if (item.project_id === p.id) opt.selected = true;
          sel.appendChild(opt);
        });
        return sel;
      }

      function buildDangerZoneEl() {
        const dz = document.createElement("div");
        dz.className = "vault-danger-zone";
        const hint = document.createElement("span");
        hint.className = "helper-note";
        hint.textContent = armed ? "Tap again to permanently remove this file." : "Remove from Vault";
        const delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.className = "btn btn-danger btn-sm";
        delBtn.setAttribute("data-vault-delete", item.id);
        delBtn.textContent = armed ? "Tap Again to Delete" : "Delete";
        dz.appendChild(hint);
        dz.appendChild(delBtn);
        return dz;
      }

      function buildRenameRowEl() {
        const wrap = document.createElement("div");
        wrap.className = "vault-rename-drawer-row";

        const form = document.createElement("form");
        form.className = "vault-rename-form";
        form.setAttribute("data-rename-form", item.id);
        form.noValidate = true;

        const inp = document.createElement("input");
        inp.type = "text";
        inp.className = "text-input vault-rename-input";
        inp.value = item.title || "";
        inp.maxLength = 80;
        inp.placeholder = "Give this creation a cool name...";
        inp.setAttribute("aria-label", "Rename " + (item.title || "creation"));

        const btn = document.createElement("button");
        btn.type = "submit";
        btn.className = "btn btn-teal btn-sm";
        btn.textContent = "Save Name";

        const errEl = document.createElement("p");
        errEl.className = "rename-inline-err hidden";
        errEl.setAttribute("role", "alert");
        errEl.setAttribute("data-rename-err", item.id);

        form.appendChild(inp);
        form.appendChild(btn);
        wrap.appendChild(form);
        wrap.appendChild(errEl);
        return wrap;
      }

      function buildPinButtonEl() {
        const btn = document.createElement("button");
        btn.type = "button";
        if (isPinned) {
          const unpinArmed = studioState.unpinArmedId === item.id;
          btn.className = "btn " + (unpinArmed ? "btn-amber" : "btn-ghost") + " btn-sm";
          btn.setAttribute("data-vault-unpin", item.id);
          btn.textContent = unpinArmed ? "Tap Again to Unpin (10d left)" : "Unpin (10d left)";
        } else {
          btn.className = "btn btn-teal btn-sm";
          btn.setAttribute("data-vault-pin", item.id);
          btn.textContent = "Keep Forever (Pin)";
        }
        return btn;
      }

      if (isPackIcon) {
        const pngUrl = App.safeUrl(urls.png || ("/api/aux/vault/" + encodeURIComponent(item.id) + "/download?fmt=png"));
        const primaryRow = document.createElement("div");
        primaryRow.className = "vault-primary-actions";
        const dlBtn = document.createElement("button");
        dlBtn.type = "button";
        dlBtn.className = "btn btn-teal btn-sm";
        dlBtn.setAttribute("data-dl-url", pngUrl);
        dlBtn.setAttribute("data-dl-name", safeName + ".png");
        dlBtn.textContent = "Download PNG";
        primaryRow.appendChild(dlBtn);
        primaryRow.appendChild(buildPinButtonEl());
        card.appendChild(primaryRow);
        card.appendChild(buildDangerZoneEl());
      } else if (isThumb) {
        const pngUrl = App.safeUrl(urls.png || ("/api/aux/vault/" + encodeURIComponent(item.id) + "/download?fmt=png"));
        const primaryRow = document.createElement("div");
        primaryRow.className = "vault-primary-actions";

        const dlBtn = document.createElement("button");
        dlBtn.type = "button";
        dlBtn.className = "btn btn-teal btn-sm";
        dlBtn.setAttribute("data-dl-url", pngUrl);
        dlBtn.setAttribute("data-dl-name", safeName + ".png");
        dlBtn.textContent = "Download PNG";

        const vidBtn = document.createElement("button");
        vidBtn.type = "button";
        vidBtn.className = "btn btn-primary btn-sm";
        vidBtn.setAttribute("data-open-viz-cover", item.id);
        vidBtn.setAttribute("data-open-viz", "");
        vidBtn.textContent = "Make Video";

        const iconBtn = document.createElement("button");
        iconBtn.type = "button";
        iconBtn.className = "btn btn-ghost btn-sm";
        iconBtn.setAttribute("data-make-pack-icon", item.id);
        iconBtn.textContent = "Make Pack Icon";

        const moreBtn = document.createElement("button");
        moreBtn.type = "button";
        moreBtn.className = "btn btn-ghost btn-sm";
        moreBtn.setAttribute("data-vault-more", item.id);
        moreBtn.setAttribute("aria-expanded", moreOpen ? "true" : "false");
        moreBtn.textContent = moreOpen ? "Less" : "More";

        primaryRow.appendChild(dlBtn);
        primaryRow.appendChild(vidBtn);
        primaryRow.appendChild(iconBtn);
        primaryRow.appendChild(moreBtn);
        card.appendChild(primaryRow);

        if (moreOpen) {
          const moreDrawer = document.createElement("div");
          moreDrawer.className = "vault-more-drawer";
          moreDrawer.appendChild(buildRenameRowEl());
          const moreRow = document.createElement("div");
          moreRow.className = "vault-actions-row";
          moreRow.appendChild(buildPinButtonEl());
          moreRow.appendChild(buildProjectSelectEl());
          moreDrawer.appendChild(moreRow);
          moreDrawer.appendChild(buildDangerZoneEl());
          card.appendChild(moreDrawer);
        }
      } else {
        const mp3Url = App.safeUrl(urls.mp3 || ("/api/aux/vault/" + encodeURIComponent(item.id) + "/download?fmt=mp3"));
        const wavUrl = App.safeUrl(urls.wav || ("/api/aux/vault/" + encodeURIComponent(item.id) + "/download?fmt=wav"));
        const mp4Url = App.safeUrl(urls.mp4 || "");
        const shortsUrl = App.safeUrl(urls.shorts_mp4 || "");

        // Primary 3 buttons below Hero Play waveform (total = 4 clean actions!)
        const primaryRow = document.createElement("div");
        primaryRow.className = "vault-primary-actions";

        const mp3Btn = document.createElement("button");
        mp3Btn.type = "button";
        mp3Btn.className = "btn btn-primary btn-sm";
        mp3Btn.setAttribute("data-dl-url", mp3Url);
        mp3Btn.setAttribute("data-dl-name", safeName + ".mp3");
        mp3Btn.textContent = "Save MP3";

        const mcToggleBtn = document.createElement("button");
        mcToggleBtn.type = "button";
        mcToggleBtn.className = "btn btn-teal btn-sm";
        mcToggleBtn.setAttribute("data-vault-mc-toggle", item.id);
        mcToggleBtn.setAttribute("aria-expanded", mcOpen ? "true" : "false");
        mcToggleBtn.textContent = mcOpen ? "Hide Minecraft" : "Put in Minecraft";

        const moreBtn = document.createElement("button");
        moreBtn.type = "button";
        moreBtn.className = "btn btn-ghost btn-sm";
        moreBtn.setAttribute("data-vault-more", item.id);
        moreBtn.setAttribute("aria-expanded", moreOpen ? "true" : "false");
        moreBtn.textContent = moreOpen ? "Less" : "More";

        primaryRow.appendChild(mp3Btn);
        primaryRow.appendChild(mcToggleBtn);
        primaryRow.appendChild(moreBtn);
        card.appendChild(primaryRow);

        // Collapsible Put in Minecraft Drawer (persisted across loadVault!)
        if (mcOpen) {
          const mcDrawer = document.createElement("div");
          mcDrawer.className = "vault-mc-drawer";
          const mcSlot = document.createElement("div");
          mcSlot.innerHTML = buildMinecraftExportHtml(item, safeName);
          if (mcSlot.firstElementChild) mcDrawer.appendChild(mcSlot.firstElementChild);
          card.appendChild(mcDrawer);
        }

        // Collapsible More Drawer (persisted across loadVault!)
        if (moreOpen) {
          const moreDrawer = document.createElement("div");
          moreDrawer.className = "vault-more-drawer";

          const moreBtns = document.createElement("div");
          moreBtns.className = "vault-actions-row";
          const moreParts = [
            '<button type="button" class="btn btn-ghost btn-sm" data-dl-url="' + App.esc(wavUrl) + '" data-dl-name="' + App.esc(safeName + ".wav") + '">Save WAV</button>',
            '<button type="button" class="btn btn-ghost btn-sm" data-open-loop="' + App.esc(item.id) + '">Loop</button>',
            '<button type="button" class="btn btn-ghost btn-sm" data-open-viz="' + App.esc(item.id) + '">Make Video</button>',
            '<button type="button" class="btn btn-primary btn-sm" data-remix-id="' + App.esc(item.id) + '">Remix</button>',
            '<button type="button" class="btn btn-ghost btn-sm" data-sheet-copy="' + App.esc(item.id) + '">Copy Sheet</button>',
            '<button type="button" class="btn btn-ghost btn-sm" data-sheet-dl="' + App.esc(item.id) + '">Song Sheet</button>',
          ];
          if (mp4Url) {
            moreParts.push('<button type="button" class="btn btn-teal btn-sm" data-dl-url="' + App.esc(mp4Url) + '" data-dl-name="' + App.esc(safeName + "-16x9.mp4") + '">Video 16:9 (.mp4)</button>');
            moreParts.push('<button type="button" class="btn btn-ghost btn-sm" data-toggle-vid="16x9" data-vid-id="' + App.esc(item.id) + '">Watch 16:9</button>');
          }
          if (shortsUrl) {
            moreParts.push('<button type="button" class="btn btn-teal btn-sm" data-dl-url="' + App.esc(shortsUrl) + '" data-dl-name="' + App.esc(safeName + "-short-9x16.mp4") + '">Short 9:16 (.mp4)</button>');
            moreParts.push('<button type="button" class="btn btn-ghost btn-sm" data-toggle-vid="9x16" data-vid-id="' + App.esc(item.id) + '">Watch Short</button>');
          }
          moreBtns.innerHTML = moreParts.join("");
          moreBtns.prepend(buildPinButtonEl());
          moreDrawer.appendChild(buildRenameRowEl());
          moreDrawer.appendChild(moreBtns);

          const openKey = studioState.openVideos[item.id];
          if (openKey === "16x9" && (urls.mp4_stream || mp4Url)) {
            const vWrap = document.createElement("div");
            vWrap.className = "vault-video-drawer";
            const vid = document.createElement("video");
            vid.className = "viz-video-player";
            vid.controls = true;
            vid.playsInline = true;
            App.attachMediaFallback(vid, urls.mp4_stream || mp4Url);
            vWrap.appendChild(vid);
            moreDrawer.appendChild(vWrap);
          } else if (openKey === "9x16" && (urls.shorts_mp4_stream || shortsUrl)) {
            const vWrap = document.createElement("div");
            vWrap.className = "vault-video-drawer";
            const vid = document.createElement("video");
            vid.className = "viz-video-player is-vertical";
            vid.controls = true;
            vid.playsInline = true;
            App.attachMediaFallback(vid, urls.shorts_mp4_stream || shortsUrl);
            vWrap.appendChild(vid);
            moreDrawer.appendChild(vWrap);
          }

          moreDrawer.appendChild(buildVoiceFxBox(item));

          const linkWrap = document.createElement("div");
          linkWrap.className = "vault-actions-row";
          linkWrap.appendChild(buildProjectSelectEl());
          moreDrawer.appendChild(linkWrap);

          moreDrawer.appendChild(buildDangerZoneEl());
          card.appendChild(moreDrawer);
        }
      }

      list.appendChild(card);
    });
  }

  function bindEvents() {
    // Vibe pills
    const vibeWrap = document.getElementById("vibePills");
    if (vibeWrap) {
      vibeWrap.addEventListener("click", (e) => {
        const pill = e.target.closest(".vibe-pill");
        if (!pill) return;
        const vibe = pill.getAttribute("data-vibe") || "";
        const input = document.getElementById("studioSoundsLike");
        if (!input) return;
        const cur = input.value.trim();
        if (!cur) {
          input.value = vibe;
        } else if (cur.toLowerCase().indexOf(vibe.toLowerCase()) !== -1) {
          const parts = cur.split(",").map((s) => s.trim()).filter((s) => s && s.toLowerCase() !== vibe.toLowerCase());
          input.value = parts.join(", ");
        } else {
          input.value = cur + ", " + vibe;
        }
        syncVibePills();
      });
    }

    const soundsInput = document.getElementById("studioSoundsLike");
    if (soundsInput) soundsInput.addEventListener("input", syncVibePills);

    const modeWrap = document.getElementById("modePills");
    if (modeWrap) {
      modeWrap.addEventListener("click", (e) => {
        const btn = e.target.closest(".mode-pill");
        if (btn) selectMode(btn.getAttribute("data-mode"));
      });
    }

    const durWrap = document.getElementById("durationPills");
    if (durWrap) {
      durWrap.addEventListener("click", (e) => {
        const btn = e.target.closest(".dur-pill");
        if (btn) selectDuration(btn.getAttribute("data-duration"));
      });
    }

    const toggleLyricsBtn = document.getElementById("toggleLyricsBtn");
    if (toggleLyricsBtn) {
      toggleLyricsBtn.addEventListener("click", () => {
        const panel = document.getElementById("lyricsPanel");
        if (!panel) return;
        const hidden = panel.classList.toggle("hidden");
        toggleLyricsBtn.setAttribute("aria-expanded", hidden ? "false" : "true");
      });
    }

    const cowriteBtn = document.getElementById("cowriteLyricsBtn");
    if (cowriteBtn) cowriteBtn.addEventListener("click", handleCowriteLyrics);

    const clearRemixBtn = document.getElementById("clearRemixBtn");
    if (clearRemixBtn) clearRemixBtn.addEventListener("click", () => setRemixSource(null));

    const genLyricsBtn = document.getElementById("generateLyricsBtn");
    if (genLyricsBtn) genLyricsBtn.addEventListener("click", handleGenerateLyrics);

    const studioForm = document.getElementById("studioForm");
    if (studioForm) studioForm.addEventListener("submit", handleMakeMusic);

    const jumpVaultBtn = document.getElementById("studioJumpVaultBtn");
    if (jumpVaultBtn) jumpVaultBtn.addEventListener("click", () => App.setTab("vault"));

    const refreshVaultBtn = document.getElementById("refreshVaultBtn");
    if (refreshVaultBtn) refreshVaultBtn.addEventListener("click", loadVault);

    const filterBar = document.getElementById("vaultFilterBar");
    if (filterBar) {
      filterBar.addEventListener("click", (e) => {
        const chip = e.target.closest(".filter-chip");
        if (!chip) return;
        studioState.vaultKind = chip.getAttribute("data-kind") || "all";
        filterBar.querySelectorAll(".filter-chip").forEach((c) => {
          c.classList.toggle("is-active", c === chip);
        });
        applyVaultFilters();
      });
    }

    const vaultSearch = document.getElementById("vaultSearchInput");
    if (vaultSearch) {
      vaultSearch.addEventListener("input", () => {
        studioState.vaultSearchQuery = vaultSearch.value || "";
        applyVaultFilters();
      });
    }

    const vaultSortSel = document.getElementById("vaultSortSelect");
    if (vaultSortSel) {
      vaultSortSel.addEventListener("change", () => {
        const val = String(vaultSortSel.value || "newest");
        studioState.vaultSort = (val === "expiring_soon" || val === "pinned_first") ? val : "newest";
        applyVaultFilters();
      });
    }

    const pinnedOnlyBtn = document.getElementById("vaultPinnedOnlyBtn");
    if (pinnedOnlyBtn) {
      pinnedOnlyBtn.addEventListener("click", () => {
        studioState.vaultPinnedOnly = !studioState.vaultPinnedOnly;
        if (studioState.vaultPinnedOnly) {
          studioState.vaultExpiringOnly = false;
        }
        applyVaultFilters();
      });
    }

    const expSoonBtn = document.getElementById("vaultExpiringSoonBtn");
    if (expSoonBtn) {
      expSoonBtn.addEventListener("click", () => {
        studioState.vaultExpiringOnly = !studioState.vaultExpiringOnly;
        if (studioState.vaultExpiringOnly) {
          studioState.vaultPinnedOnly = false;
        }
        applyVaultFilters();
      });
    }

    const reviewExpiringBtn = document.getElementById("reviewExpiringBtn");
    if (reviewExpiringBtn) {
      reviewExpiringBtn.addEventListener("click", () => {
        studioState.vaultKind = "all";
        studioState.vaultExpiringOnly = true;
        studioState.vaultPinnedOnly = false;
        const bar = document.getElementById("vaultFilterBar");
        if (bar) {
          bar.querySelectorAll(".filter-chip").forEach((c) => {
            c.classList.toggle("is-active", c.getAttribute("data-kind") === "all");
          });
        }
        toggleVaultFiltersDrawer(true);
        applyVaultFilters();
      });
    }

    // R14-A: Collapsible Filters & Single-Active Studio Tools launcher
    const filtersToggleBtn = document.getElementById("vaultFiltersToggleBtn");
    if (filtersToggleBtn) {
      filtersToggleBtn.addEventListener("click", () => toggleVaultFiltersDrawer());
    }

    const studioToolsBtn = document.getElementById("vaultStudioToolsToggleBtn");
    if (studioToolsBtn) {
      studioToolsBtn.addEventListener("click", () => toggleStudioToolsMenu());
    }

    const closeToolBtn = document.getElementById("closeStudioToolBtn");
    if (closeToolBtn) {
      closeToolBtn.addEventListener("click", () => closeStudioTool());
    }

    document.querySelectorAll(".studio-tool-btn[data-studio-tool]").forEach((btn) => {
      btn.addEventListener("click", () => openStudioTool(btn.getAttribute("data-studio-tool") || ""));
    });
    syncStudioToolsUi();

    // Delegated downloads, Minecraft 12-disc export, and Visualizer shortcuts
    document.addEventListener("click", (e) => {
      const dlBtn = e.target.closest("[data-dl-url]");
      if (dlBtn) {
        App.triggerDownload(dlBtn.getAttribute("data-dl-url"), dlBtn.getAttribute("data-dl-name"));
        return;
      }
      const mcBtn = e.target.closest("[data-mc-dl]");
      if (mcBtn) {
        const kind = mcBtn.getAttribute("data-mc-dl") || "java";
        const itemId = mcBtn.getAttribute("data-mc-id") || "";
        const base = App.safeUrl(mcBtn.getAttribute("data-mc-base") || "");
        const stem = mcBtn.getAttribute("data-mc-name") || "aux-disc";
        const disc = getSelectedDisc(itemId);
        const iconId = getSelectedPackIcon(itemId);
        if (!base) return;
        const sep = base.indexOf("?") === -1 ? "?" : "&";
        let url = base + sep + "disc=" + encodeURIComponent(disc);
        if (iconId) url += "&icon_id=" + encodeURIComponent(iconId);
        const ext = kind === "bedrock" ? ".mcpack" : ".zip";
        App.triggerDownload(url, stem + "-" + disc + ext);
        App.toast("Downloading " + (kind === "bedrock" ? "Bedrock" : "Java") + " disc (" + disc + ")!", "success");
        return;
      }
      const sheetCopyBtn = e.target.closest("[data-sheet-copy]");
      if (sheetCopyBtn) {
        const sid = sheetCopyBtn.getAttribute("data-sheet-copy") || "";
        const found = App.state.vaultItems.find((v) => v.id === sid);
        if (found) copySongSheetText(formatSongSheet(found));
        return;
      }
      const sheetDlBtn = e.target.closest("[data-sheet-dl]");
      if (sheetDlBtn) {
        const sid = sheetDlBtn.getAttribute("data-sheet-dl") || "";
        const found = App.state.vaultItems.find((v) => v.id === sid);
        if (found) downloadSongSheetText(formatSongSheet(found), found.title);
        return;
      }
      const discAudBtn = e.target.closest("[data-disc-audition]");
      if (discAudBtn) {
        const fmt = discAudBtn.getAttribute("data-disc-audition") === "bedrock" ? "bedrock" : "java";
        const itemId = discAudBtn.getAttribute("data-mc-id") || "";
        const disc = getSelectedDisc(itemId);
        const box = discAudBtn.closest(".mc-export-box");
        const statusEl = box ? box.querySelector("[data-disc-audition-status]") : null;
        const url = "/api/aux/vault/" + encodeURIComponent(itemId) + "/audition-cue?format=" + fmt + "&disc=" + encodeURIComponent(disc);
        auditionArchiveCue(url, statusEl, discAudBtn);
        return;
      }
      const sfxAudBtn = e.target.closest("[data-sfx-audition]");
      if (sfxAudBtn) {
        const fmt = sfxAudBtn.getAttribute("data-sfx-audition") === "bedrock" ? "bedrock" : "java";
        const slot = sfxAudBtn.getAttribute("data-sfx-slot-id") || "";
        const card = sfxAudBtn.closest(".sfx-slot-card");
        const sel = card ? card.querySelector("[data-sfx-slot]") : null;
        const itemId = String((sel && sel.value) || "").trim();
        if (!itemId) {
          App.toast("Pick a Vault sound for this slot first!", "warn");
          return;
        }
        const statusEl = document.getElementById("sfxAuditionStatus");
        const url = "/api/aux/vault/sfx-audition?format=" + fmt + "&slot=" + encodeURIComponent(slot) + "&item_id=" + encodeURIComponent(itemId);
        auditionArchiveCue(url, statusEl, sfxAudBtn);
        return;
      }
      const fxAudBtn = e.target.closest("[data-voice-fx-audition]");
      if (fxAudBtn) {
        runVoiceFx(fxAudBtn.getAttribute("data-voice-fx-audition") || "", true, fxAudBtn);
        return;
      }
      const fxSaveBtn = e.target.closest("[data-voice-fx-save]");
      if (fxSaveBtn) {
        runVoiceFx(fxSaveBtn.getAttribute("data-voice-fx-save") || "", false, fxSaveBtn);
        return;
      }
      const remixBtn = e.target.closest("[data-remix-id]");
      if (remixBtn) {
        const rid = remixBtn.getAttribute("data-remix-id") || "";
        const found = App.state.vaultItems.find((v) => v.id === rid);
        if (found) startRemixFromVault(found);
        return;
      }
      const openLoopBtn = e.target.closest("[data-open-loop]");
      if (openLoopBtn) {
        const lid = openLoopBtn.getAttribute("data-open-loop") || "";
        const found = App.state.vaultItems.find((v) => v.id === lid);
        if (found) openLoopWorkbench(found);
        return;
      }
      const openVizBtn = e.target.closest("[data-open-viz]");
      if (openVizBtn) {
        const songId = openVizBtn.getAttribute("data-open-viz") || "";
        const aspect = openVizBtn.getAttribute("data-open-viz-aspect") || "16:9";
        const coverId = openVizBtn.getAttribute("data-open-viz-cover") || "";
        App.setTab("youtube");
        if (App.modules.youtube && App.modules.youtube.openVisualizerForSong) {
          App.modules.youtube.openVisualizerForSong(songId, coverId, aspect);
        }
        return;
      }
      const jumpBtn = e.target.closest("[data-jump-tab]");
      if (jumpBtn) {
        App.setTab(jumpBtn.getAttribute("data-jump-tab"));
      }
    });

    document.addEventListener("change", (e) => {
      const fxSel = e.target.closest("[data-voice-fx-select]");
      if (fxSel) {
        const fid = fxSel.getAttribute("data-voice-fx-select") || "";
        if (fid) studioState.selectedVoiceFx[fid] = fxSel.value || "epic_announcer";
        return;
      }
      const iconSel = e.target.closest("[data-icon-select]");
      if (iconSel) {
        const iid = iconSel.getAttribute("data-icon-select") || "";
        if (iid) studioState.selectedPackIcons[iid] = iconSel.value || "";
        return;
      }
      const discSel = e.target.closest("[data-disc-select]");
      if (!discSel) return;
      const itemId = discSel.getAttribute("data-disc-select") || "";
      if (itemId) {
        studioState.selectedDiscs[itemId] = discSel.value || "cat";
      }
    });

    // Vault rename / delete / link / drawers delegation
    const vaultList = document.getElementById("vaultList");
    if (vaultList) {
      vaultList.addEventListener("click", async (e) => {
        const pinBtn = e.target.closest("[data-vault-pin]");
        if (pinBtn) {
          e.stopPropagation();
          await handleVaultPinClick(pinBtn.getAttribute("data-vault-pin") || "", pinBtn);
          return;
        }
        const unpinBtn = e.target.closest("[data-vault-unpin]");
        if (unpinBtn) {
          e.stopPropagation();
          await handleVaultUnpinClick(unpinBtn.getAttribute("data-vault-unpin") || "", unpinBtn);
          return;
        }
        const moreBtn = e.target.closest("[data-vault-more]");
        if (moreBtn) {
          const id = moreBtn.getAttribute("data-vault-more") || "";
          studioState.expandedVaultCards[id] = !studioState.expandedVaultCards[id];
          applyVaultFilters();
          return;
        }
        const mcToggleBtn = e.target.closest("[data-vault-mc-toggle]");
        if (mcToggleBtn) {
          const id = mcToggleBtn.getAttribute("data-vault-mc-toggle") || "";
          studioState.mcOpenVaultCards[id] = !studioState.mcOpenVaultCards[id];
          applyVaultFilters();
          return;
        }
        const makeIconBtn = e.target.closest("[data-make-pack-icon]");
        if (makeIconBtn) {
          const id = makeIconBtn.getAttribute("data-make-pack-icon") || "";
          packIconState.explicitSelection = id;
          const srcSel = document.getElementById("packIconSourceSelect");
          if (srcSel && id) {
            srcSel.value = id;
            loadPackIconSource();
          }
          openStudioTool("packIconCard");
          const cardEl = document.getElementById("packIconCard");
          if (cardEl && cardEl.scrollIntoView) cardEl.scrollIntoView({ behavior: "smooth", block: "start" });
          return;
        }
        const renBtn = e.target.closest("[data-vault-rename]");
        if (renBtn) {
          studioState.renameItemId = renBtn.getAttribute("data-vault-rename") || "";
          loadVault();
          return;
        }
        const vidToggle = e.target.closest("[data-toggle-vid]");
        if (vidToggle) {
          const vId = vidToggle.getAttribute("data-vid-id") || "";
          const vMode = vidToggle.getAttribute("data-toggle-vid") || "16x9";
          studioState.openVideos[vId] = studioState.openVideos[vId] === vMode ? "" : vMode;
          loadVault();
          return;
        }
        if (e.target.closest("[data-rename-cancel]")) {
          studioState.renameItemId = "";
          loadVault();
          return;
        }
        const delBtn = e.target.closest("[data-vault-delete]");
        if (delBtn) {
          const id = delBtn.getAttribute("data-vault-delete") || "";
          if (studioState.deleteArmedId !== id) {
            studioState.deleteArmedId = id;
            window.clearTimeout(studioState.deleteArmTimer);
            studioState.deleteArmTimer = window.setTimeout(() => {
              studioState.deleteArmedId = "";
              loadVault();
            }, 4500);
            loadVault();
            return;
          }
          studioState.deleteArmedId = "";
          const res = await App.api("/api/aux/vault/" + encodeURIComponent(id), { method: "DELETE" });
          if (res.ok) {
            App.toast("Removed from your Vault.", "info");
            loadVault();
            if (App.modules.youtube && App.modules.youtube.loadProjects) {
              App.modules.youtube.loadProjects();
            }
          } else {
            App.toast("Could not remove that item right now.", "error");
          }
        }
      });

      vaultList.addEventListener("submit", async (e) => {
        const form = e.target.closest("[data-rename-form]");
        if (!form) return;
        e.preventDefault();
        const id = form.getAttribute("data-rename-form") || "";
        const inp = form.querySelector("input");
        const submitBtn = form.querySelector('button[type="submit"]');
        const errEl = form.parentElement ? form.parentElement.querySelector("[data-rename-err]") : null;
        const showErr = (msg) => {
          if (errEl) {
            errEl.textContent = msg;
            errEl.classList.remove("hidden");
          } else {
            App.toast(msg, "error");
          }
        };
        if (errEl) {
          errEl.textContent = "";
          errEl.classList.add("hidden");
        }
        const nextTitle = String((inp && inp.value) || "").trim();
        if (!nextTitle) {
          showErr("Type a title (1 to 80 letters or numbers) first!");
          return;
        }
        if (nextTitle.length > 80) {
          showErr("Keep the name under 80 characters!");
          return;
        }
        if (submitBtn) {
          submitBtn.disabled = true;
          submitBtn.textContent = "Saving...";
        }
        const res = await App.api("/api/aux/vault/" + encodeURIComponent(id), {
          method: "PATCH",
          body: { title: nextTitle },
        });
        if (submitBtn) {
          submitBtn.disabled = false;
          submitBtn.textContent = "Save Name";
        }
        if (res.ok) {
          studioState.renameItemId = "";
          const savedTitle = (res.data && res.data.item && res.data.item.title) || nextTitle;
          App.orbAction("success", "spark", "Renamed!");
          App.toast("Renamed to \"" + savedTitle + "\"!", "success");
          loadVault();
        } else {
          const msg = (res.data && (res.data.message || res.data.error)) || "Could not rename that creation right now.";
          showErr(msg);
        }
      });

      vaultList.addEventListener("change", async (e) => {
        const sel = e.target.closest("[data-vault-link]");
        if (!sel) return;
        const id = sel.getAttribute("data-vault-link") || "";
        const projectId = sel.value || null;
        const res = await App.api("/api/aux/vault/" + encodeURIComponent(id), {
          method: "PATCH",
          body: { project_id: projectId },
        });
        if (res.ok) {
          App.toast(projectId ? "Linked to your YouTube video!" : "Unlinked from video.", "success");
          if (App.modules.youtube && App.modules.youtube.loadProjects) {
            App.modules.youtube.loadProjects();
          }
        }
      });
    }
  }

  /* ========================
     R2-D: INTRO DUCKING MIXER + 3-SFX MINECRAFT PACK
     ======================== */
  function syncVaultTools() {
    const audioItems = App.state.vaultItems.filter(isAudioVaultItem);

    const voiceSorted = audioItems.slice().sort((a, b) => {
      const av = String(a.category || a.kind || "").toLowerCase().indexOf("voice") !== -1 ? 0 : 1;
      const bv = String(b.category || b.kind || "").toLowerCase().indexOf("voice") !== -1 ? 0 : 1;
      return av - bv;
    });

    const bedSorted = audioItems.slice().sort((a, b) => {
      const ab = String(a.category || a.kind || "").toLowerCase().indexOf("voice") !== -1 ? 1 : 0;
      const bb = String(b.category || b.kind || "").toLowerCase().indexOf("voice") !== -1 ? 1 : 0;
      return ab - bb;
    });

    const sfxSorted = audioItems.slice().sort((a, b) => {
      const as = String(a.category || a.kind || "").toLowerCase() === "sfx" ? 0 : 1;
      const bs = String(b.category || b.kind || "").toLowerCase() === "sfx" ? 0 : 1;
      return as - bs;
    });

    const voiceSel = document.getElementById("mixVoiceSelect");
    if (voiceSel) {
      const prev = voiceSel.value;
      if (!voiceSorted.length) {
        voiceSel.innerHTML = '<option value="">Make a Voice Intro first...</option>';
      } else {
        voiceSel.innerHTML = voiceSorted.map((v) =>
          '<option value="' + App.esc(v.id) + '">' + App.esc(v.title || v.id) + "</option>"
        ).join("");
        if (prev && voiceSorted.some((v) => v.id === prev)) voiceSel.value = prev;
      }
    }

    const bedSel = document.getElementById("mixBedSelect");
    if (bedSel) {
      const prev = bedSel.value;
      if (!bedSorted.length) {
        bedSel.innerHTML = '<option value="">Make a Beat or Song first...</option>';
      } else {
        bedSel.innerHTML = bedSorted.map((v) =>
          '<option value="' + App.esc(v.id) + '">' + App.esc(v.title || v.id) + "</option>"
        ).join("");
        if (prev && bedSorted.some((v) => v.id === prev)) bedSel.value = prev;
      }
    }

    document.querySelectorAll("[data-sfx-slot]").forEach((sel) => {
      const prev = sel.value;
      const opts = ['<option value="">Skip this slot</option>'].concat(
        sfxSorted.map((v) => '<option value="' + App.esc(v.id) + '">' + App.esc(v.title || v.id) + "</option>")
      );
      sel.innerHTML = opts.join("");
      if (prev && sfxSorted.some((v) => v.id === prev)) sel.value = prev;
    });

    renderPlaysoundCard();
    syncPackIconCropper();
    syncAlbumBuilder();
    renderSoundboard();
    renderSoundboardEditor();
  }

  /* ========================
     R10-D: 256x256 MINECRAFT PACK ICON SQUARE CROPPER
     ======================== */
  function isUnstampedCoverThumb(v) {
    if (!v) return false;
    const kind = String(v.kind || "").toLowerCase();
    const srcAct = String(v.source_action || v.source_kind || "").toLowerCase();
    if (kind === "overlay_thumb" || srcAct === "overlay_thumb") return false;
    if (v.overlay_text || (v.meta && v.meta.overlay_text)) return false;
    if (/\bstamp(?:ed)?\b|hook cover/i.test(String(v.title || ""))) return false;
    if (/\bstamped\s+thumbnail\b/i.test(String(v.about || v.prompt || ""))) return false;
    return true;
  }

  function syncPackIconCropper() {
    const srcSel = document.getElementById("packIconSourceSelect");
    const albumIconSel = document.getElementById("albumIconSelect");
    const thumbs = App.state.vaultItems.filter(isThumbnailVaultItem);
    const icons = App.state.vaultItems.filter(isPackIconVaultItem);

    if (srcSel) {
      const prev = packIconState.explicitSelection || srcSel.value;
      srcSel.textContent = "";
      if (!thumbs.length) {
        const opt = document.createElement("option");
        opt.value = "";
        opt.textContent = "Make a 16:9 thumbnail in YouTube tab first...";
        srcSel.appendChild(opt);
      } else {
        // R11-POLISH: prefer unstamped cover PNGs by default, preserving explicit stamped selection!
        const unstamped = thumbs.filter(isUnstampedCoverThumb);
        const ordered = unstamped.concat(thumbs.filter((t) => !isUnstampedCoverThumb(t)));
        ordered.forEach((t) => {
          const opt = document.createElement("option");
          opt.value = t.id;
          opt.textContent = t.title || t.id;
          srcSel.appendChild(opt);
        });
        if (prev && ordered.some((t) => t.id === prev)) {
          srcSel.value = prev;
        } else {
          srcSel.value = ordered[0].id;
        }
      }
      loadPackIconSource();
    }

    if (albumIconSel) {
      const prevIcon = albumIconSel.value;
      albumIconSel.textContent = "";
      const defOpt = document.createElement("option");
      defOpt.value = "";
      defOpt.textContent = "Default Astra Pack Icon";
      albumIconSel.appendChild(defOpt);
      icons.forEach((ic) => {
        const opt = document.createElement("option");
        opt.value = ic.id;
        opt.textContent = ic.title || ic.id;
        albumIconSel.appendChild(opt);
      });
      if (prevIcon && icons.some((ic) => ic.id === prevIcon)) {
        albumIconSel.value = prevIcon;
      }
    }
  }

  async function loadPackIconSource() {
    const srcSel = document.getElementById("packIconSourceSelect");
    const id = String((srcSel && srcSel.value) || "").trim();
    if (!id) {
      packIconState.loadedId = "";
      packIconState.img = null;
      drawPackIconCanvas();
      return;
    }
    if (packIconState.loadedId === id && packIconState.img) {
      drawPackIconCanvas();
      return;
    }
    const thumb = App.state.vaultItems.find((v) => v.id === id);
    const url = App.safeUrl(
      (thumb && thumb.urls && (thumb.urls.stream || thumb.urls.png)) ||
      ("/api/aux/vault/" + encodeURIComponent(id) + "/download?fmt=png&inline=1")
    );
    if (!url) {
      drawPackIconCanvas();
      return;
    }
    try {
      const headers = {};
      if (App.state.sessionId) headers["X-Aux-Session"] = App.state.sessionId;
      const resp = await fetch(url, { credentials: "same-origin", headers });
      if (!resp.ok) {
        drawPackIconCanvas();
        return;
      }
      const blob = await resp.blob();
      const objUrl = URL.createObjectURL(blob);
      const img = new Image();
      img.onload = () => {
        packIconState.loadedId = id;
        packIconState.img = img;
        packIconState.panX = 0;
        packIconState.panY = 0;
        URL.revokeObjectURL(objUrl);
        drawPackIconCanvas();
      };
      img.onerror = () => {
        URL.revokeObjectURL(objUrl);
        drawPackIconCanvas();
      };
      img.src = objUrl;
    } catch (_err) {
      drawPackIconCanvas();
    }
  }

  function drawPackIconCanvas() {
    const canvas = document.getElementById("packIconCanvas");
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const S = 256;
    ctx.clearRect(0, 0, S, S);

    if (!packIconState.img) {
      const grad = ctx.createLinearGradient(0, 0, S, S);
      grad.addColorStop(0, "#1C1630");
      grad.addColorStop(1, "#100C20");
      ctx.fillStyle = grad;
      ctx.fillRect(0, 0, S, S);
      ctx.strokeStyle = "rgba(168, 131, 255, 0.25)";
      ctx.lineWidth = 2;
      ctx.strokeRect(12, 12, S - 24, S - 24);
      ctx.fillStyle = "#C5BDD9";
      ctx.font = '700 18px "Space Grotesk", system-ui, sans-serif';
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText("256x256 Icon", S / 2, S / 2);
      return;
    }

    const img = packIconState.img;
    const zoom = Math.max(1.0, Math.min(2.5, Number(packIconState.zoom) || 1.0));
    const coverScale = Math.max(S / Math.max(1, img.width), S / Math.max(1, img.height)) * zoom;
    const dw = img.width * coverScale;
    const dh = img.height * coverScale;
    const maxPanX = Math.max(0, (dw - S) / 2);
    const maxPanY = Math.max(0, (dh - S) / 2);
    packIconState.panX = Math.max(-maxPanX, Math.min(maxPanX, packIconState.panX));
    packIconState.panY = Math.max(-maxPanY, Math.min(maxPanY, packIconState.panY));

    const dx = (S - dw) / 2 + packIconState.panX;
    const dy = (S - dh) / 2 + packIconState.panY;
    ctx.drawImage(img, dx, dy, dw, dh);
  }

  async function handleSavePackIcon() {
    const srcSel = document.getElementById("packIconSourceSelect");
    const titleInp = document.getElementById("packIconTitleInput");
    const canvas = document.getElementById("packIconCanvas");
    const btn = document.getElementById("savePackIconBtn");
    const sourceId = String((srcSel && srcSel.value) || "").trim();

    if (!sourceId) {
      App.toast("Pick a Vault cover thumbnail first!", "warn");
      return;
    }
    if (!canvas) return;
    drawPackIconCanvas();

    let pngDataUrl = "";
    try {
      pngDataUrl = canvas.toDataURL("image/png");
    } catch (_err) {
      App.toast("Could not read icon pixels right now.", "error");
      return;
    }

    if (btn) {
      btn.disabled = true;
      btn.textContent = "Saving Icon...";
    }
    const body = { png_data_url: pngDataUrl };
    const title = String((titleInp && titleInp.value) || "").trim();
    if (title) body.title = title;

    const res = await App.api("/api/aux/vault/" + encodeURIComponent(sourceId) + "/pack-icon", {
      method: "POST",
      body,
    });

    if (btn) {
      btn.disabled = false;
      btn.textContent = "Save Pack Icon";
    }

    if (res.ok && res.data && res.data.item) {
      if (titleInp) titleInp.value = "";
      App.orbAction("success", "boom", "Pack icon saved!");
      App.toast("256x256 Pack Icon saved! Select it on any disc or album pack.", "success");
      await loadVault();
      const albumIconSel = document.getElementById("albumIconSelect");
      if (albumIconSel) albumIconSel.value = res.data.item.id;
    } else {
      App.toast((res.data && (res.data.message || res.data.error)) || "Could not save pack icon right now.", "error");
    }
  }

  /* ========================
     R7-A: HONEST CREATOR BADGES SHELF (textContent only, 0 streaks/ads)
     ======================== */
  async function loadMilestones() {
    const res = await App.api("/api/aux/milestones");
    if (!res.ok || !res.data) return;
    const list = Array.isArray(res.data.milestones)
      ? res.data.milestones
      : (Array.isArray(res.data.items) ? res.data.items : []);
    studioState.milestones = list;
    studioState.milestonesEarnedCount = typeof res.data.earned_count === "number"
      ? res.data.earned_count
      : list.filter((m) => m.earned !== false && m.state !== "locked").length;
    studioState.milestonesTotalCount = typeof res.data.total_count === "number"
      ? res.data.total_count
      : list.length;
    renderMilestones();
  }

  function highlightVaultCard(itemId) {
    const cards = document.querySelectorAll("#vaultList .vault-card");
    let target = null;
    cards.forEach((c) => {
      c.classList.remove("is-highlighted");
      if (c.getAttribute("data-vault-id") === itemId) target = c;
    });
    if (target) {
      target.classList.add("is-highlighted");
      target.scrollIntoView({ behavior: "smooth", block: "center" });
      window.setTimeout(() => target.classList.remove("is-highlighted"), 2600);
      return true;
    }
    return false;
  }

  function renderMilestones() {
    const grid = document.getElementById("milestonesGrid");
    const badge = document.getElementById("milestonesCountBadge");
    if (!grid) return;

    const list = studioState.milestones;
    const earnedCnt = typeof studioState.milestonesEarnedCount === "number"
      ? studioState.milestonesEarnedCount
      : list.filter((m) => m.earned !== false && m.state !== "locked").length;
    const totalCnt = typeof studioState.milestonesTotalCount === "number"
      ? studioState.milestonesTotalCount
      : list.length;
    if (badge) badge.textContent = totalCnt ? (earnedCnt + " / " + totalCnt + " earned") : "0 earned";
    grid.textContent = "";

    if (!list.length) {
      const p = document.createElement("p");
      p.className = "helper-note";
      p.textContent = "Make your first song, seamless loop, or Minecraft disc to earn your first Creator Badge!";
      grid.appendChild(p);
      return;
    }

    list.forEach((m) => {
      const code = String(m.code || m.milestone_code || m.id || "");
      const state = String(m.state || (m.earned === false ? "locked" : m.available === false ? "archived_10d" : "active")).toLowerCase();
      const earned = m.earned !== false && state !== "locked";
      const isLiveLink = earned && state === "active" && m.available !== false && Boolean(m.ref_id);

      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "milestone-btn" + (earned ? (isLiveLink ? "" : " is-archived") : " is-archived");
      btn.setAttribute("data-milestone-code", code);

      const pill = document.createElement("span");
      if (!earned) {
        pill.className = "status-pill status-purple";
        pill.textContent = "Next Goal";
      } else if (isLiveLink) {
        pill.className = "status-pill status-teal";
        pill.textContent = "Earned - Open";
      } else if (state === "deleted") {
        pill.className = "status-pill status-amber";
        pill.textContent = "Earned (Removed)";
      } else if (state === "archived_10d") {
        pill.className = "status-pill status-amber";
        pill.textContent = "Archived after 10 days";
      } else {
        pill.className = "status-pill status-teal";
        pill.textContent = "Earned";
      }

      const title = document.createElement("span");
      title.className = "milestone-title";
      title.textContent = String(m.title || code || "Creator Badge");

      const meta = document.createElement("span");
      meta.className = "milestone-meta";
      if (!earned) {
        meta.textContent = String(m.description || "Create in AUX to unlock!");
      } else {
        const earnedDate = String(m.earned_at || "").slice(0, 10);
        const refLabel = m.ref_title ? String(m.ref_title) : "";
        meta.textContent = [refLabel, earnedDate ? ("Earned " + earnedDate) : ""].filter(Boolean).join(" | ") || "Earned in AUX";
      }

      btn.appendChild(pill);
      btn.appendChild(title);
      btn.appendChild(meta);

      btn.addEventListener("click", () => {
        if (!earned) {
          App.toast(String(m.description || "Create in AUX to earn this badge!"), "info");
          return;
        }
        if (isLiveLink) {
          const kind = String(m.ref_kind || "").toLowerCase();
          if (kind === "youtube_project" || kind === "youtube") {
            App.setTab("youtube");
            App.toast("Opened your YouTube Studio project!", "success");
            return;
          }
          if (!highlightVaultCard(m.ref_id)) {
            studioState.vaultKind = "all";
            loadVault().then(() => {
              if (!highlightVaultCard(m.ref_id)) {
                App.toast("Badge earned for " + String(m.ref_title || m.title || "your creation") + "!", "info");
              }
            });
          }
          return;
        }
        const msg = String(m.archive_message || "").trim();
        if (msg) {
          App.toast(msg + " Your Creator Badge stays forever!", "info");
        } else if (state === "deleted") {
          App.toast("That clip was removed, and your Creator Badge stays forever!", "info");
        } else if (state === "archived_10d") {
          App.toast("That creation was archived after 10 days, and your Creator Badge stays forever!", "info");
        } else {
          App.toast("Badge earned in Creator Studio!", "success");
        }
      });

      grid.appendChild(btn);
    });
  }

  /* ========================
     R7-D: 9-PAD LIVE SOUNDBOARD (polyphonic AudioBuffer pool <=24 MiB)
     ======================== */
  async function loadSoundboard() {
    const res = await App.api("/api/aux/soundboard");
    if (!res.ok || !res.data) return;
    const raw = Array.isArray(res.data.pads) ? res.data.pads : [];
    const bySlot = new Map();
    raw.forEach((p) => {
      const s = Number(p.slot);
      if (Number.isInteger(s) && s >= 0 && s < 9) {
        bySlot.set(s, p);
      }
    });
    soundboardState.pads = [];
    for (let i = 0; i < 9; i += 1) {
      soundboardState.pads.push(bySlot.get(i) || { slot: i, item_id: "", label: "", available: false });
    }
    renderSoundboard();
    renderSoundboardEditor();
  }

  function stopAllSoundboardPads() {
    soundboardState.activeVoices.forEach((src) => {
      try { src.stop(); } catch (_err) {}
      try { src.disconnect(); } catch (_err) {}
    });
    soundboardState.activeVoices = [];
    soundboardState.fallbackAudios.forEach((a) => {
      try {
        a.pause();
        a.currentTime = 0;
      } catch (_err) {}
    });
  }

  function cacheSoundboardBuffer(itemId, audioBuffer) {
    const pcmBytes = audioBuffer.length * Math.max(1, audioBuffer.numberOfChannels || 1) * 4;
    if (pcmBytes > MAX_SOUNDBOARD_PCM_BYTES) return false;
    while (soundboardState.pcmBytesTotal + pcmBytes > MAX_SOUNDBOARD_PCM_BYTES && soundboardState.bufferPool.size > 0) {
      const oldestKey = soundboardState.bufferPool.keys().next().value;
      const entry = soundboardState.bufferPool.get(oldestKey);
      if (entry) soundboardState.pcmBytesTotal -= entry.bytes;
      soundboardState.bufferPool.delete(oldestKey);
    }
    soundboardState.bufferPool.set(itemId, { buffer: audioBuffer, bytes: pcmBytes });
    soundboardState.pcmBytesTotal += pcmBytes;
    return true;
  }

  function playFallbackAudioPad(itemId, url) {
    const clean = App.safeUrl(url);
    if (!clean) return;
    let a = soundboardState.fallbackAudios.get(itemId);
    if (!a) {
      a = document.createElement("audio");
      a.preload = "auto";
      App.attachMediaFallback(a, clean);
      soundboardState.fallbackAudios.set(itemId, a);
    }
    try { a.currentTime = 0; } catch (_err) {}
    a.play().catch(() => {});
  }

  function playBufferedVoice(ctx, audioBuffer) {
    while (soundboardState.activeVoices.length >= MAX_SOUNDBOARD_VOICES) {
      const oldest = soundboardState.activeVoices.shift();
      try { oldest.stop(); } catch (_err) {}
      try { oldest.disconnect(); } catch (_err) {}
    }
    const src = ctx.createBufferSource();
    src.buffer = audioBuffer;
    src.connect(ctx.destination);
    src.onended = () => {
      const idx = soundboardState.activeVoices.indexOf(src);
      if (idx !== -1) soundboardState.activeVoices.splice(idx, 1);
    };
    soundboardState.activeVoices.push(src);
    src.start(0);
  }

  async function triggerSoundboardPad(pad, btnEl) {
    if (!pad || !pad.item_id) {
      const ed = document.getElementById("soundboardEditor");
      const toggleBtn = document.getElementById("toggleSoundboardEditBtn");
      if (ed) ed.classList.remove("hidden");
      if (toggleBtn) toggleBtn.setAttribute("aria-expanded", "true");
      App.toast("Pick a Vault sound for Pad " + (pad ? pad.slot + 1 : 1) + " below!", "info");
      return;
    }

    const liveItem = App.state.vaultItems.find((v) => v.id === pad.item_id);
    if (pad.available === false && !liveItem) {
      const ed = document.getElementById("soundboardEditor");
      if (ed) ed.classList.remove("hidden");
      App.toast("That clip expired after 10 days. Pick a fresh sound for this pad!", "warn");
      return;
    }

    if (btnEl) {
      btnEl.classList.add("is-firing");
      window.setTimeout(() => btnEl.classList.remove("is-firing"), 200);
    }
    App.orbAction("acting", "spark");

    const streamUrl = (liveItem && liveItem.urls && (liveItem.urls.mp3 || liveItem.urls.stream || liveItem.urls.wav)) ||
      pad.stream_url ||
      ("/api/aux/vault/" + encodeURIComponent(pad.item_id) + "/download?fmt=mp3&inline=1");
    const dur = Number((liveItem && liveItem.duration_secs) || pad.duration_secs || 0);

    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx || dur > 30) {
      playFallbackAudioPad(pad.item_id, streamUrl);
      return;
    }

    if (!soundboardState.audioCtx) {
      soundboardState.audioCtx = new AudioCtx();
    }
    const ctx = soundboardState.audioCtx;
    if (ctx.state === "suspended") {
      ctx.resume().catch(() => {});
    }

    const cached = soundboardState.bufferPool.get(pad.item_id);
    if (cached && cached.buffer) {
      playBufferedVoice(ctx, cached.buffer);
      return;
    }

    try {
      const clean = App.safeUrl(streamUrl);
      if (!clean) return;
      const headers = {};
      if (App.state.sessionId) headers["X-Aux-Session"] = App.state.sessionId;
      const resp = await fetch(clean, { credentials: "same-origin", headers });
      if (!resp.ok) {
        playFallbackAudioPad(pad.item_id, streamUrl);
        return;
      }
      const cl = Number(resp.headers.get("content-length") || "0");
      if (cl > MAX_SOUNDBOARD_FETCH_BYTES) {
        playFallbackAudioPad(pad.item_id, streamUrl);
        return;
      }
      const bytes = await resp.arrayBuffer();
      if (bytes.byteLength > MAX_SOUNDBOARD_FETCH_BYTES) {
        playFallbackAudioPad(pad.item_id, streamUrl);
        return;
      }
      const decoded = await ctx.decodeAudioData(bytes);
      if (decoded.duration > 30 || !cacheSoundboardBuffer(pad.item_id, decoded)) {
        playFallbackAudioPad(pad.item_id, streamUrl);
        return;
      }
      if (ctx.state === "suspended") await ctx.resume();
      playBufferedVoice(ctx, decoded);
    } catch (_err) {
      playFallbackAudioPad(pad.item_id, streamUrl);
    }
  }

  function renderSoundboard() {
    const grid = document.getElementById("soundboardGrid");
    if (!grid) return;
    grid.textContent = "";

    const pads = soundboardState.pads.length === 9
      ? soundboardState.pads
      : Array.from({ length: 9 }, (_, i) => ({ slot: i, item_id: "", label: "", available: false }));

    pads.forEach((pad, idx) => {
      const liveItem = pad.item_id ? App.state.vaultItems.find((v) => v.id === pad.item_id) : null;
      const isEmpty = !pad.item_id;
      const isExpired = !isEmpty && pad.available === false && !liveItem;

      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "pad-btn pad-tone-" + (idx % 5) + (isEmpty ? " is-empty" : isExpired ? " is-expired" : "");
      btn.setAttribute("data-pad-slot", String(idx));

      const num = document.createElement("span");
      num.className = "pad-slot-num";
      num.textContent = "Pad " + (idx + 1);

      const lbl = document.createElement("span");
      lbl.className = "pad-label-txt";
      if (isEmpty) lbl.textContent = "+ Assign";
      else if (isExpired) lbl.textContent = (pad.label || "Clip") + " (Expired)";
      else lbl.textContent = String(pad.label || (liveItem && liveItem.title) || "Play");

      btn.appendChild(num);
      btn.appendChild(lbl);
      btn.addEventListener("click", () => triggerSoundboardPad(pad, btn));
      grid.appendChild(btn);
    });
  }

  function renderSoundboardEditor() {
    const host = document.getElementById("soundboardEditRows");
    if (!host) return;
    const audioItems = App.state.vaultItems.filter(isAudioVaultItem);
    const pads = soundboardState.pads.length === 9
      ? soundboardState.pads
      : Array.from({ length: 9 }, (_, i) => ({ slot: i, item_id: "", label: "", available: false }));

    host.textContent = "";
    pads.forEach((pad, idx) => {
      const row = document.createElement("div");
      row.className = "soundboard-edit-row";

      const tag = document.createElement("span");
      tag.className = "status-pill status-purple";
      tag.textContent = "Pad " + (idx + 1);

      const sel = document.createElement("select");
      sel.className = "select-input";
      sel.setAttribute("data-pad-edit-item", String(idx));
      sel.setAttribute("aria-label", "Pad " + (idx + 1) + " sound");
      const emptyOpt = document.createElement("option");
      emptyOpt.value = "";
      emptyOpt.textContent = "Empty pad";
      sel.appendChild(emptyOpt);
      audioItems.forEach((it) => {
        const opt = document.createElement("option");
        opt.value = it.id;
        opt.textContent = it.title || it.id;
        if (it.id === pad.item_id) opt.selected = true;
        sel.appendChild(opt);
      });

      const inp = document.createElement("input");
      inp.type = "text";
      inp.className = "text-input";
      inp.maxLength = 32;
      inp.placeholder = "Short pad label...";
      inp.value = String(pad.label || "");
      inp.setAttribute("data-pad-edit-label", String(idx));
      inp.setAttribute("aria-label", "Pad " + (idx + 1) + " label");

      row.appendChild(tag);
      row.appendChild(sel);
      row.appendChild(inp);
      host.appendChild(row);
    });
  }

  async function saveSoundboardLayout() {
    const pads = [];
    for (let i = 0; i < 9; i += 1) {
      const sel = document.querySelector('[data-pad-edit-item="' + i + '"]');
      const inp = document.querySelector('[data-pad-edit-label="' + i + '"]');
      const itemId = String((sel && sel.value) || "").trim();
      const label = String((inp && inp.value) || "").trim();
      if (itemId) {
        const item = App.state.vaultItems.find((v) => v.id === itemId);
        pads.push({
          slot: i,
          item_id: itemId,
          label: label || (item ? String(item.title || "Pad " + (i + 1)).slice(0, 32) : "Pad " + (i + 1)),
        });
      }
    }

    const btn = document.getElementById("saveSoundboardBtn");
    if (btn) {
      btn.disabled = true;
      btn.textContent = "Saving...";
    }

    const res = await App.api("/api/aux/soundboard", {
      method: "PUT",
      body: { pads },
    });

    if (btn) {
      btn.disabled = false;
      btn.textContent = "Save Pad Layout";
    }

    if (res.ok) {
      App.toast("Soundboard pads saved!", "success");
      await loadSoundboard();
      const ed = document.getElementById("soundboardEditor");
      const toggleBtn = document.getElementById("toggleSoundboardEditBtn");
      if (ed) ed.classList.add("hidden");
      if (toggleBtn) toggleBtn.setAttribute("aria-expanded", "false");
    } else {
      App.toast((res.data && (res.data.message || res.data.error)) || "Could not save soundboard pads right now.", "error");
    }
  }

  /* ========================
     R4-D: MULTI-SONG MINECRAFT SOUNDTRACK ALBUM BUILDER
     ======================== */
  function nextUnusedAlbumSlot() {
    const used = new Set(studioState.albumRows.map((r) => r.disc));
    const free = studioState.discSlots.find((s) => !used.has(s.id));
    return free ? free.id : "cat";
  }

  function sortAudioPinnedFirst(items) {
    const active = Array.isArray(items) ? items.filter(isAudioVaultItem) : [];
    return typeof App.sortPinnedFirst === "function" ? App.sortPinnedFirst(active) : active;
  }

  function syncAlbumBuilder() {
    const audioItems = sortAudioPinnedFirst(App.state.vaultItems);
    const validIds = new Set(audioItems.map((v) => v.id));

    studioState.albumRows = studioState.albumRows.filter((r) => !r.itemId || validIds.has(r.itemId));
    if (!studioState.albumRows.length && audioItems.length >= 2) {
      studioState.albumRows = [
        { itemId: audioItems[0].id, disc: "cat" },
        { itemId: audioItems[1].id, disc: "pigstep" },
      ];
    } else if (!studioState.albumRows.length && audioItems.length === 1) {
      studioState.albumRows = [{ itemId: audioItems[0].id, disc: "cat" }];
    }

    renderAlbumRows(audioItems);
  }

  function renderAlbumRows(audioItems) {
    // Any album change makes a previously inspected manifest stale, so hide it.
    closeAlbumInspector();
    const list = document.getElementById("albumRowsList");
    const badge = document.getElementById("albumCountBadge");
    const errEl = document.getElementById("albumErrorNote");
    const addBtn = document.getElementById("albumAddRowBtn");
    if (!list) return;

    const items = sortAudioPinnedFirst(audioItems || App.state.vaultItems);
    const validCount = studioState.albumRows.filter((r) => Boolean(r.itemId)).length;
    if (badge) badge.textContent = validCount + " / 12 tracks";
    if (addBtn) addBtn.disabled = studioState.albumRows.length >= 12 || !items.length;

    const slotCounts = {};
    studioState.albumRows.forEach((r) => {
      if (r.disc) slotCounts[r.disc] = (slotCounts[r.disc] || 0) + 1;
    });
    const hasDup = Object.keys(slotCounts).some((k) => slotCounts[k] > 1);

    if (errEl) {
      if (hasDup) {
        errEl.classList.remove("hidden");
        errEl.textContent = "Each album track needs its own unique Minecraft disc slot! Change the highlighted disc.";
      } else {
        errEl.classList.add("hidden");
        errEl.textContent = "";
      }
    }

    list.textContent = "";
    if (!items.length) {
      const p = document.createElement("p");
      p.className = "helper-note";
      p.textContent = "Make at least 2 songs in Song Lab to pack them into a custom Minecraft Soundtrack Album!";
      list.appendChild(p);
      return;
    }

    studioState.albumRows.forEach((row, idx) => {
      const isDup = slotCounts[row.disc] > 1;
      const wrap = document.createElement("div");
      wrap.className = "album-row" + (isDup ? " is-dup" : "");
      wrap.setAttribute("data-album-idx", String(idx));

      const trackSel = document.createElement("select");
      trackSel.className = "select-input album-track-select";
      trackSel.setAttribute("aria-label", "Album track " + (idx + 1));
      items.forEach((it) => {
        const opt = document.createElement("option");
        opt.value = it.id;
        const baseTitle = it.title || it.id;
        opt.textContent = it.pinned === true ? ("(Pinned) " + baseTitle) : baseTitle;
        if (it.id === row.itemId) opt.selected = true;
        trackSel.appendChild(opt);
      });
      trackSel.addEventListener("change", () => {
        studioState.albumRows[idx].itemId = trackSel.value;
        renderAlbumRows();
      });

      const slotSel = document.createElement("select");
      slotSel.className = "select-input album-slot-select";
      slotSel.setAttribute("aria-label", "Album disc slot " + (idx + 1));
      studioState.discSlots.forEach((sl) => {
        const opt = document.createElement("option");
        opt.value = sl.id;
        opt.textContent = "Disc: " + (sl.label || sl.id);
        if (sl.id === row.disc) opt.selected = true;
        slotSel.appendChild(opt);
      });
      slotSel.addEventListener("change", () => {
        studioState.albumRows[idx].disc = slotSel.value;
        renderAlbumRows();
      });

      const audBtn = document.createElement("button");
      audBtn.type = "button";
      audBtn.className = "btn btn-ghost btn-sm";
      audBtn.textContent = "Audition";
      audBtn.addEventListener("click", () => {
        const r = studioState.albumRows[idx];
        if (!r || !r.itemId) return;
        const url = "/api/aux/vault/" + encodeURIComponent(r.itemId) + "/audition-cue?format=bedrock&disc=" + encodeURIComponent(r.disc || "cat");
        auditionArchiveCue(url, document.getElementById("albumAuditionStatus"), audBtn);
      });

      const remBtn = document.createElement("button");
      remBtn.type = "button";
      remBtn.className = "btn btn-danger btn-sm";
      remBtn.textContent = "Remove";
      remBtn.addEventListener("click", () => {
        studioState.albumRows.splice(idx, 1);
        renderAlbumRows();
      });

      wrap.appendChild(trackSel);
      wrap.appendChild(slotSel);
      wrap.appendChild(audBtn);
      wrap.appendChild(remBtn);
      list.appendChild(wrap);
    });
  }

  function downloadAlbumPack(edition) {
    const valid = validatedAlbumRows();
    if (!valid) return;

    const tracksParam = valid.map((r) => r.itemId + ":" + r.disc).join(",");
    const isBedrock = edition === "bedrock";
    const base = isBedrock ? "/api/aux/vault/album-pack.mcpack" : "/api/aux/vault/album-pack.zip";
    const albumIconSel = document.getElementById("albumIconSelect");
    const iconId = String((albumIconSel && albumIconSel.value) || "").trim();
    let url = base + "?tracks=" + encodeURIComponent(tracksParam);
    if (iconId) url += "&icon_id=" + encodeURIComponent(iconId);
    const fname = isBedrock ? "mycraft-soundtrack-album.mcpack" : "mycraft-soundtrack-album.zip";
    App.triggerDownload(url, fname);
    App.toast("Downloading " + (isBedrock ? "Bedrock" : "Java") + " Album (" + valid.length + " discs)!", "success");
  }

  function validatedAlbumRows() {
    const valid = studioState.albumRows.filter((r) => r.itemId && r.disc);
    if (valid.length < 2) {
      App.toast("Add at least 2 tracks to build a Soundtrack Album!", "warn");
      return null;
    }
    if (valid.length > 12) {
      App.toast("An album can hold up to 12 Minecraft discs!", "warn");
      return null;
    }
    const seen = new Set();
    for (let i = 0; i < valid.length; i += 1) {
      if (seen.has(valid[i].disc)) {
        App.toast("Pick a different Minecraft disc slot for each track first!", "warn");
        return null;
      }
      seen.add(valid[i].disc);
    }
    return valid;
  }

  /* ========================
     R6-F: ALBUM MANIFEST INSPECTOR (real .mcpack parse, textContent only)
     ======================== */
  function formatBytes(n) {
    const b = Number(n || 0);
    if (b >= 1048576) return (b / 1048576).toFixed(1) + " MB";
    if (b >= 1024) return Math.round(b / 1024) + " KB";
    return b + " B";
  }

  function closeAlbumInspector() {
    const drawer = document.getElementById("albumInspectDrawer");
    const btn = document.getElementById("inspectAlbumBtn");
    if (drawer) {
      drawer.classList.add("hidden");
      drawer.textContent = "";
    }
    if (btn) {
      btn.setAttribute("aria-expanded", "false");
      btn.textContent = "Inspect Album Manifest";
    }
  }

  function renderAlbumInspector(data) {
    const drawer = document.getElementById("albumInspectDrawer");
    if (!drawer) return;
    drawer.textContent = "";
    drawer.classList.remove("hidden");

    const entries = Array.isArray(data.entries) ? data.entries : [];
    const okCount = entries.filter((en) => en.valid_ogg).length;

    const head = document.createElement("div");
    head.className = "album-inspect-head";
    const title = document.createElement("span");
    title.className = "plan-label";
    title.textContent = "Verified Bedrock Album Manifest";
    const sum = document.createElement("span");
    sum.className = "status-pill " + (okCount === entries.length && entries.length ? "status-teal" : "status-amber");
    sum.textContent = okCount + " of " + entries.length + " discs verified";
    head.appendChild(title);
    head.appendChild(sum);
    drawer.appendChild(head);

    const meta = document.createElement("p");
    meta.className = "helper-note";
    meta.textContent = "Format version " + String(data.format_version || 2) + (data.pack_uuid ? " | Pack ID " + String(data.pack_uuid).slice(0, 8) : "");
    drawer.appendChild(meta);

    if (!entries.length) {
      const empty = document.createElement("p");
      empty.className = "helper-note";
      empty.textContent = "No disc entries were found in this album. Check your tracks and try again!";
      drawer.appendChild(empty);
      return;
    }

    entries.forEach((en) => {
      const row = document.createElement("div");
      row.className = "album-inspect-row" + (en.valid_ogg ? "" : " is-bad");
      row.setAttribute("data-inspect-slot", String(en.slot || ""));

      const m = document.createElement("div");
      m.className = "album-inspect-meta";
      const name = document.createElement("strong");
      name.textContent = "Disc " + String(en.label || en.slot || "?") + ": " + String(en.title || en.item_id || "Track");
      const cue = document.createElement("span");
      cue.className = "playsound-label";
      cue.textContent = String(en.cue_key || ("record." + (en.slot || "")));
      const path = document.createElement("code");
      path.className = "album-inspect-path";
      path.textContent = String(en.archive_entry || "");
      m.appendChild(name);
      m.appendChild(cue);
      m.appendChild(path);

      const badges = document.createElement("div");
      badges.className = "album-inspect-badges";
      const okPill = document.createElement("span");
      okPill.className = "status-pill " + (en.valid_ogg ? "status-teal" : "status-blush");
      okPill.textContent = en.valid_ogg ? "OggS OK" : "Audio check failed";
      const sizePill = document.createElement("span");
      sizePill.className = "status-pill status-purple";
      sizePill.textContent = formatBytes(en.ogg_bytes);
      badges.appendChild(okPill);
      badges.appendChild(sizePill);

      const playBtn = document.createElement("button");
      playBtn.type = "button";
      playBtn.className = "btn btn-ghost btn-sm";
      playBtn.textContent = "Play";
      playBtn.addEventListener("click", () => {
        const url = App.safeUrl(en.audition_url) ||
          ("/api/aux/vault/" + encodeURIComponent(String(en.item_id || "")) + "/audition-cue?format=bedrock&disc=" + encodeURIComponent(String(en.slot || "cat")));
        auditionArchiveCue(url, document.getElementById("albumAuditionStatus"), playBtn);
      });
      badges.appendChild(playBtn);

      row.appendChild(m);
      row.appendChild(badges);
      drawer.appendChild(row);
    });
  }

  async function inspectAlbumManifest() {
    const drawer = document.getElementById("albumInspectDrawer");
    const btn = document.getElementById("inspectAlbumBtn");
    if (drawer && !drawer.classList.contains("hidden")) {
      closeAlbumInspector();
      return;
    }
    const valid = validatedAlbumRows();
    if (!valid) return;

    const tracksParam = valid.map((r) => r.itemId + ":" + r.disc).join(",");
    if (btn) {
      btn.disabled = true;
      btn.textContent = "Inspecting pack...";
    }
    const res = await App.api("/api/aux/vault/album-inspect?tracks=" + encodeURIComponent(tracksParam));
    if (btn) {
      btn.disabled = false;
      btn.textContent = "Hide Album Manifest";
      btn.setAttribute("aria-expanded", "true");
    }

    if (res.ok && res.data && res.data.ok !== false) {
      renderAlbumInspector(res.data);
      App.orbAction("success", "spark", "Album verified!");
    } else {
      closeAlbumInspector();
      App.toast((res.data && (res.data.message || res.data.error)) || "Could not inspect that album right now.", "warn");
    }
  }

  function renderPlaysoundCard() {
    const list = document.getElementById("sfxPlaysoundList");
    if (!list) return;
    const pickedSlots = [];
    document.querySelectorAll("[data-sfx-slot]").forEach((sel) => {
      if (sel.value) pickedSlots.push(sel.getAttribute("data-sfx-slot"));
    });
    const toShow = pickedSlots.length
      ? studioState.sfxSlots.filter((s) => pickedSlots.indexOf(s.id) !== -1)
      : studioState.sfxSlots;

    list.innerHTML = toShow.map((slot) => {
      const jCmd = slot.java_cmd || ("/playsound minecraft:" + slot.java_sound + " master @s");
      const bCmd = slot.bedrock_cmd || ("/playsound " + slot.bedrock_sound + " @s");
      return (
        '<div class="playsound-row">' +
        '<div class="playsound-meta"><span class="playsound-label">' + App.esc(slot.label) + " (Java)</span>" +
        '<code class="playsound-cmd">' + App.esc(jCmd) + "</code></div>" +
        '<button type="button" class="btn btn-ghost btn-sm playsound-copy-btn" data-copy-cmd="' + App.esc(jCmd) + '">Copy</button>' +
        "</div>" +
        '<div class="playsound-row">' +
        '<div class="playsound-meta"><span class="playsound-label">' + App.esc(slot.label) + " (Bedrock)</span>" +
        '<code class="playsound-cmd">' + App.esc(bCmd) + "</code></div>" +
        '<button type="button" class="btn btn-ghost btn-sm playsound-copy-btn" data-copy-cmd="' + App.esc(bCmd) + '">Copy</button>' +
        "</div>"
      );
    }).join("");
  }

  async function handleMixIntro(e) {
    e.preventDefault();
    const voiceId = String((document.getElementById("mixVoiceSelect") || {}).value || "").trim();
    const bedId = String((document.getElementById("mixBedSelect") || {}).value || "").trim();
    const title = String((document.getElementById("mixTitleInput") || {}).value || "").trim();

    if (!voiceId || !bedId) {
      App.toast("Pick both a Voice clip and a Music Beat first!", "warn");
      return;
    }

    const btn = document.getElementById("mixIntroBtn");
    if (btn) {
      btn.disabled = true;
      btn.textContent = "Mixing...";
    }
    App.orbAction("acting", "spark", "Mixing intro...");

    const body = { voice_id: voiceId, bed_id: bedId };
    if (title) body.title = title;

    const res = await App.api("/api/aux/vault/mix-intro", {
      method: "POST",
      body,
    });

    if (btn) {
      btn.disabled = false;
      btn.textContent = "Mix Channel Intro";
    }

    if (res.ok && res.data && res.data.item) {
      const inp = document.getElementById("mixTitleInput");
      if (inp) inp.value = "";
      App.orbAction("success", "boom", "Intro mixed!");
      App.toast("Awesome! Your auto-ducked Channel Intro is in My Vault!", "success");
      loadVault();
    } else {
      const errMsg = (res.data && (res.data.message || res.data.error)) || "Could not mix that intro right now.";
      App.toast(errMsg, "error");
      App.orbAction("idle", "flinch", "Ready to create");
    }
  }

  function downloadSfxPack(edition) {
    const params = [];
    document.querySelectorAll("[data-sfx-slot]").forEach((sel) => {
      const slot = sel.getAttribute("data-sfx-slot");
      const val = String(sel.value || "").trim();
      if (slot && val) {
        params.push(encodeURIComponent(slot) + "=" + encodeURIComponent(val));
      }
    });
    if (!params.length) {
      App.toast("Pick at least 1 sound slot (Level Up, Boss Entrance, or Victory Fanfare) first!", "warn");
      return;
    }
    const isBedrock = edition === "bedrock";
    const base = isBedrock ? "/api/aux/vault/sfx-pack.mcpack" : "/api/aux/vault/sfx-pack.zip";
    const url = base + "?" + params.join("&");
    const fname = isBedrock ? "mycraft-3sfx-pack.mcpack" : "mycraft-3sfx-pack.zip";
    App.triggerDownload(url, fname);
    App.toast("Downloading " + (isBedrock ? "Bedrock" : "Java") + " 3-SFX Pack!", "success");
  }

  /* ========================
     R2-A: SAMPLE-CONTINUOUS LOOP WORKBENCH
     ======================== */
  function stopLoopPreview() {
    if (loopState.previewSource) {
      try {
        loopState.previewSource.stop();
      } catch (_err) {}
      try {
        loopState.previewSource.disconnect();
      } catch (_err) {}
      loopState.previewSource = null;
    }
    const stopBtn = document.getElementById("loopStopBtn");
    if (stopBtn) stopBtn.classList.add("hidden");
  }

  function clampLoopParams() {
    const dur = Math.max(1.2, Number(loopState.duration) || 15);
    loopState.duration = dur;
    let s = Number.isFinite(loopState.start) ? loopState.start : 0;
    let e = Number.isFinite(loopState.end) ? loopState.end : dur;
    s = Math.max(0, Math.min(dur - 1.0, s));
    e = Math.max(s + 1.0, Math.min(dur, e));
    const len = e - s;
    const maxFade = Math.min(2.5, Math.max(0.05, len / 3.0));
    let f = Number.isFinite(loopState.crossfade) ? loopState.crossfade : 0.6;
    f = Math.max(0.05, Math.min(maxFade, f));
    loopState.start = Number(s.toFixed(2));
    loopState.end = Number(e.toFixed(2));
    loopState.crossfade = Number(f.toFixed(2));
  }

  function drawLoopCanvas() {
    const canvas = document.getElementById("loopWaveCanvas");
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    const cssW = Math.max(180, Math.round(rect.width || 320));
    const cssH = Math.max(84, Math.round(rect.height || 112));
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const w = Math.round(cssW * dpr);
    const h = Math.round(cssH * dpr);
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
    }
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.clearRect(0, 0, w, h);

    const dur = Math.max(1.0, loopState.duration);
    const sRatio = loopState.start / dur;
    const eRatio = loopState.end / dur;
    const fRatio = loopState.crossfade / dur;

    // Shaded active loop region & crossfade seam highlight
    const sX = Math.round(sRatio * w);
    const eX = Math.round(eRatio * w);
    const fW = Math.max(2, Math.round(fRatio * w));
    ctx.fillStyle = "rgba(168, 131, 255, 0.14)";
    ctx.fillRect(sX, 0, Math.max(2, eX - sX), h);

    ctx.fillStyle = "rgba(255, 211, 154, 0.24)";
    ctx.fillRect(sX, 0, Math.min(fW, Math.max(0, eX - sX)), h);
    ctx.fillRect(Math.max(sX, eX - fW), 0, Math.min(fW, Math.max(0, eX - sX)), h);

    const bars = loopState.peaks.length ? loopState.peaks : hashBars("loop", 64);
    const n = bars.length;
    const gap = Math.max(2, Math.round(2 * dpr));
    const barW = Math.max(2, Math.floor((w - gap * (n - 1)) / n));
    const totalW = n * barW + (n - 1) * gap;
    const offsetX = Math.max(0, Math.floor((w - totalW) / 2));
    const midY = h / 2;

    for (let i = 0; i < n; i += 1) {
      const r = i / n;
      const inLoop = r >= sRatio && r <= eRatio;
      const inFade = inLoop && (r <= sRatio + fRatio || r >= eRatio - fRatio);
      const barH = Math.max(Math.round(6 * dpr), Math.round(bars[i] * (h - 14 * dpr)));
      const x = offsetX + i * (barW + gap);
      const y = Math.round(midY - barH / 2);
      if (inFade) ctx.fillStyle = "#FFD39A";
      else if (inLoop) ctx.fillStyle = i % 2 === 0 ? "#73E7D3" : "#A883FF";
      else ctx.fillStyle = "rgba(81, 67, 95, 0.65)";
      ctx.fillRect(x, y, barW, barH);
    }

    // Crisp vertical markers at exact Start and End
    ctx.fillStyle = "#73E7D3";
    ctx.fillRect(Math.max(0, sX - 1), 0, Math.max(2, Math.round(2 * dpr)), h);
    ctx.fillStyle = "#D2BCFF";
    ctx.fillRect(Math.min(w - 2, eX - 1), 0, Math.max(2, Math.round(2 * dpr)), h);
  }

  function syncLoopUi() {
    clampLoopParams();
    const sIn = document.getElementById("loopStartInput");
    const eIn = document.getElementById("loopEndInput");
    const fIn = document.getElementById("loopFadeInput");
    const sHandle = document.getElementById("loopStartHandle");
    const eHandle = document.getElementById("loopEndHandle");
    const summary = document.getElementById("loopSummaryLine");

    if (sIn) {
      sIn.max = String(Math.max(0, Number((loopState.duration - 1.0).toFixed(2))));
      sIn.value = loopState.start.toFixed(2);
    }
    if (eIn) {
      eIn.max = String(Number(loopState.duration.toFixed(2)));
      eIn.value = loopState.end.toFixed(2);
    }
    if (fIn) {
      const maxFade = Math.min(2.5, Math.max(0.05, (loopState.end - loopState.start) / 3.0));
      fIn.max = String(Number(maxFade.toFixed(2)));
      fIn.value = loopState.crossfade.toFixed(2);
    }

    const sPct = Math.max(4, Math.min(92, (loopState.start / loopState.duration) * 100));
    const ePct = Math.max(Math.min(96, sPct + 6), Math.min(96, (loopState.end / loopState.duration) * 100));
    if (sHandle) sHandle.style.left = sPct.toFixed(2) + "%";
    if (eHandle) eHandle.style.left = ePct.toFixed(2) + "%";

    const outLen = Math.max(0.1, loopState.end - loopState.start - loopState.crossfade);
    if (summary) {
      summary.textContent =
        "Seamless loop: " + outLen.toFixed(2) + "s (trim " + loopState.start.toFixed(1) + "s to " + loopState.end.toFixed(1) + "s, " + loopState.crossfade.toFixed(2) + "s blend)";
    }

    drawLoopCanvas();
  }

  function openLoopWorkbench(item) {
    if (!item) return;
    stopLoopPreview();
    App.pauseAllAudio(null);
    loopState.item = item;
    loopState.duration = Math.max(1.5, Number(item.duration_secs) || 15);
    loopState.start = 0;
    loopState.end = Number(loopState.duration.toFixed(2));
    loopState.crossfade = Number(Math.min(0.8, Math.max(0.05, (loopState.end - loopState.start) / 6)).toFixed(2));
    loopState.peaks = hashBars((item.id || "") + (item.title || ""), 64);
    if (loopState.bufferItemId !== item.id) {
      loopState.audioBuffer = null;
      loopState.bufferItemId = "";
    }

    const titleEl = document.getElementById("loopModalTitle");
    const metaEl = document.getElementById("loopSourceMeta");
    const nameIn = document.getElementById("loopTitleInput");
    const modal = document.getElementById("loopModal");
    if (titleEl) titleEl.textContent = "Loop Workbench: " + (item.title || "Track");
    if (metaEl) metaEl.textContent = "Drag the glowing S and E handles or nudge by 0.1s, then tap Hear the Join!";
    if (nameIn) nameIn.value = (item.title || "Track") + " (Loop)";
    if (modal) modal.classList.remove("hidden");

    window.setTimeout(syncLoopUi, 15);
  }

  function closeLoopWorkbench() {
    stopLoopPreview();
    const modal = document.getElementById("loopModal");
    if (modal) modal.classList.add("hidden");
  }

  function extractBufferPeaks(audioBuffer, count) {
    const ch = audioBuffer.getChannelData(0);
    const step = Math.max(1, Math.floor(ch.length / count));
    const peaks = [];
    let maxPeak = 0.01;
    for (let i = 0; i < count; i += 1) {
      let peak = 0;
      const base = i * step;
      const end = Math.min(ch.length, base + step);
      for (let j = base; j < end; j += 4) {
        const a = Math.abs(ch[j]);
        if (a > peak) peak = a;
      }
      peaks.push(peak);
      if (peak > maxPeak) maxPeak = peak;
    }
    return peaks.map((p) => 0.14 + (p / maxPeak) * 0.84);
  }

  async function fetchCappedAudioBytes(url) {
    const clean = App.safeUrl(url);
    if (!clean) throw new Error("Missing audio URL");
    const headers = {};
    if (App.state.sessionId) headers["X-Aux-Session"] = App.state.sessionId;
    const resp = await fetch(clean, { credentials: "same-origin", headers });
    if (!resp.ok) throw new Error("Could not load audio (" + resp.status + ")");
    const cl = Number(resp.headers.get("content-length") || "0");
    if (cl > MAX_LOOP_DECODE_BYTES) throw new Error("Track is too large for browser preview (max 25 MB).");

    if (!resp.body || !resp.body.getReader) {
      const ab = await resp.arrayBuffer();
      if (ab.byteLength > MAX_LOOP_DECODE_BYTES) throw new Error("Track is too large for browser preview (max 25 MB).");
      return ab;
    }

    const reader = resp.body.getReader();
    const chunks = [];
    let total = 0;
    while (true) {
      const part = await reader.read();
      if (part.done) break;
      const val = part.value;
      total += val.byteLength;
      if (total > MAX_LOOP_DECODE_BYTES) {
        try { reader.cancel(); } catch (_err) {}
        throw new Error("Track is too large for browser preview (max 25 MB).");
      }
      chunks.push(val);
    }
    const out = new Uint8Array(total);
    let offset = 0;
    chunks.forEach((c) => {
      out.set(c, offset);
      offset += c.byteLength;
    });
    return out.buffer;
  }

  function buildQsinJoinBuffer(ctx, srcBuf) {
    const sr = srcBuf.sampleRate;
    const chCount = Math.min(2, srcBuf.numberOfChannels || 1);
    const totalSamples = srcBuf.length;
    const sIdx = Math.max(0, Math.min(totalSamples - 1, Math.floor(loopState.start * sr)));
    const eIdx = Math.max(sIdx + 1, Math.min(totalSamples, Math.floor(loopState.end * sr)));
    const fLen = Math.max(1, Math.min(Math.floor((eIdx - sIdx) / 3), Math.floor(loopState.crossfade * sr)));

    const preMax = Math.min(Math.floor(1.8 * sr), Math.max(0, (eIdx - fLen) - sIdx));
    const postMax = Math.min(Math.floor(1.8 * sr), Math.max(0, eIdx - (sIdx + fLen)));
    const outLen = Math.max(1, preMax + fLen + postMax);

    const outBuf = ctx.createBuffer(chCount, outLen, sr);
    for (let c = 0; c < chCount; c += 1) {
      const src = srcBuf.getChannelData(c);
      const dst = outBuf.getChannelData(c);
      const preStart = (eIdx - fLen) - preMax;
      for (let i = 0; i < preMax; i += 1) {
        dst[i] = src[preStart + i] || 0;
      }
      for (let i = 0; i < fLen; i += 1) {
        const t = i / fLen;
        const fadeOut = Math.cos(t * Math.PI * 0.5);
        const fadeIn = Math.sin(t * Math.PI * 0.5);
        const a = src[(eIdx - fLen) + i] || 0;
        const b = src[sIdx + i] || 0;
        dst[preMax + i] = a * fadeOut + b * fadeIn;
      }
      for (let i = 0; i < postMax; i += 1) {
        dst[preMax + fLen + i] = src[sIdx + fLen + i] || 0;
      }
    }
    return outBuf;
  }

  async function handleHearTheJoin() {
    const item = loopState.item;
    if (!item) return;
    stopLoopPreview();
    App.pauseAllAudio(null);

    // Synchronously create & resume AudioContext inside user tap gesture (iOS Safari safe!)
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) {
      App.toast("Your browser does not support Web Audio preview, but Save Seamless Loop still works!", "warn");
      return;
    }
    if (!loopState.audioCtx) {
      loopState.audioCtx = new AudioCtx();
    }
    const ctx = loopState.audioCtx;
    if (ctx.state === "suspended") {
      ctx.resume().catch(() => {});
    }

    const btn = document.getElementById("loopHearJoinBtn");
    if (btn) {
      btn.disabled = true;
      btn.textContent = "Loading join...";
    }

    try {
      if (!loopState.audioBuffer || loopState.bufferItemId !== item.id) {
        const urls = item.urls || {};
        const srcUrl = urls.mp3 || urls.stream || urls.wav || ("/api/aux/vault/" + encodeURIComponent(item.id) + "/download?fmt=mp3&inline=1");
        const bytes = await fetchCappedAudioBytes(srcUrl);
        const decoded = await ctx.decodeAudioData(bytes);
        loopState.audioBuffer = decoded;
        loopState.bufferItemId = item.id;
        loopState.duration = Math.max(1.2, decoded.duration);
        if (loopState.end > loopState.duration) loopState.end = Number(loopState.duration.toFixed(2));
        loopState.peaks = extractBufferPeaks(decoded, 64);
        syncLoopUi();
      }

      if (ctx.state === "suspended") await ctx.resume();
      const joinBuf = buildQsinJoinBuffer(ctx, loopState.audioBuffer);
      const src = ctx.createBufferSource();
      src.buffer = joinBuf;
      src.connect(ctx.destination);
      src.onended = () => {
        if (loopState.previewSource === src) {
          loopState.previewSource = null;
          const sBtn = document.getElementById("loopStopBtn");
          if (sBtn) sBtn.classList.add("hidden");
        }
      };
      loopState.previewSource = src;
      src.start(0);
      const stopBtn = document.getElementById("loopStopBtn");
      if (stopBtn) stopBtn.classList.remove("hidden");
    } catch (err) {
      App.toast((err && err.message) || "Could not preview audio right now.", "warn");
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = "Hear the Join";
      }
    }
  }

  async function handleSaveLoop() {
    const item = loopState.item;
    if (!item) return;
    clampLoopParams();
    const title = String((document.getElementById("loopTitleInput") || {}).value || "").trim();
    const btn = document.getElementById("loopSaveBtn");
    if (btn) {
      btn.disabled = true;
      btn.textContent = "Saving Loop...";
    }
    App.orbAction("acting", "spark", "Building seamless loop...");

    const body = {
      start: loopState.start,
      end: loopState.end,
      crossfade: loopState.crossfade,
    };
    if (title) body.title = title;

    const res = await App.api("/api/aux/vault/" + encodeURIComponent(item.id) + "/loop", {
      method: "POST",
      body,
    });

    if (btn) {
      btn.disabled = false;
      btn.textContent = "Save Seamless Loop";
    }

    if (res.ok && res.data && res.data.item) {
      closeLoopWorkbench();
      App.orbAction("success", "boom", "Loop saved!");
      App.toast("Seamless loop saved to My Vault! Original track untouched.", "success");
      loadVault();
    } else {
      const errMsg = (res.data && (res.data.message || res.data.error)) || "Could not build that loop. Check start, end, and crossfade!";
      App.toast(errMsg, "error");
    }
  }

  function bindLoopAndToolEvents() {
    // R2-D Intro Mixer + 3-SFX Pack
    const mixForm = document.getElementById("mixIntroForm");
    if (mixForm) mixForm.addEventListener("submit", handleMixIntro);

    const dlJava = document.getElementById("dlSfxJavaBtn");
    const dlBedrock = document.getElementById("dlSfxBedrockBtn");
    if (dlJava) dlJava.addEventListener("click", () => downloadSfxPack("java"));
    if (dlBedrock) dlBedrock.addEventListener("click", () => downloadSfxPack("bedrock"));

    // R4-D Soundtrack Album Builder
    const addAlbumBtn = document.getElementById("albumAddRowBtn");
    if (addAlbumBtn) {
      addAlbumBtn.addEventListener("click", () => {
        const audioItems = App.state.vaultItems.filter(isAudioVaultItem);
        if (!audioItems.length) {
          App.toast("Make a song in Song Lab first!", "warn");
          return;
        }
        if (studioState.albumRows.length >= 12) {
          App.toast("Maximum 12 discs per album!", "info");
          return;
        }
        const usedItems = new Set(studioState.albumRows.map((r) => r.itemId));
        const nextItem = audioItems.find((a) => !usedItems.has(a.id)) || audioItems[0];
        studioState.albumRows.push({ itemId: nextItem.id, disc: nextUnusedAlbumSlot() });
        renderAlbumRows(audioItems);
      });
    }
    const dlAlbumJava = document.getElementById("dlAlbumJavaBtn");
    const dlAlbumBedrock = document.getElementById("dlAlbumBedrockBtn");
    if (dlAlbumJava) dlAlbumJava.addEventListener("click", () => downloadAlbumPack("java"));
    if (dlAlbumBedrock) dlAlbumBedrock.addEventListener("click", () => downloadAlbumPack("bedrock"));
    const inspectBtn = document.getElementById("inspectAlbumBtn");
    if (inspectBtn) inspectBtn.addEventListener("click", inspectAlbumManifest);

    // R7-D 9-Pad Live Soundboard controls
    const stopAllBtn = document.getElementById("stopAllPadsBtn");
    if (stopAllBtn) {
      stopAllBtn.addEventListener("click", () => {
        stopAllSoundboardPads();
        App.toast("All soundboard pads stopped!", "info");
      });
    }
    const toggleSbBtn = document.getElementById("toggleSoundboardEditBtn");
    const closeSbBtn = document.getElementById("closeSoundboardEditBtn");
    const saveSbBtn = document.getElementById("saveSoundboardBtn");
    if (toggleSbBtn) {
      toggleSbBtn.addEventListener("click", () => {
        const ed = document.getElementById("soundboardEditor");
        if (!ed) return;
        const hidden = ed.classList.toggle("hidden");
        toggleSbBtn.setAttribute("aria-expanded", hidden ? "false" : "true");
        if (!hidden) renderSoundboardEditor();
      });
    }
    if (closeSbBtn) {
      closeSbBtn.addEventListener("click", () => {
        const ed = document.getElementById("soundboardEditor");
        if (ed) ed.classList.add("hidden");
        if (toggleSbBtn) toggleSbBtn.setAttribute("aria-expanded", "false");
      });
    }
    if (saveSbBtn) saveSbBtn.addEventListener("click", saveSoundboardLayout);

    // R10-E Song Lab Copy / Download Song Sheet buttons
    function buildStudioDraftSheet() {
      return formatSongSheet(null, {
        title: String((document.getElementById("studioTitle") || {}).value || "").trim() || "My Song Idea",
        vibe: String((document.getElementById("studioSoundsLike") || {}).value || "").trim(),
        about: String((document.getElementById("studioAbout") || {}).value || "").trim(),
        bpm: studioState.lastLyricsBpm,
        lyrics: String((document.getElementById("studioLyrics") || {}).value || ""),
      });
    }
    const copyStudioSheet = document.getElementById("copyStudioSheetBtn");
    const dlStudioSheet = document.getElementById("dlStudioSheetBtn");
    if (copyStudioSheet) copyStudioSheet.addEventListener("click", () => copySongSheetText(buildStudioDraftSheet()));
    if (dlStudioSheet) {
      dlStudioSheet.addEventListener("click", () => {
        const t = String((document.getElementById("studioTitle") || {}).value || "").trim() || "my-song";
        downloadSongSheetText(buildStudioDraftSheet(), t);
      });
    }

    // R10-D 256x256 Pack Icon Square Cropper controls
    const piSrc = document.getElementById("packIconSourceSelect");
    const piZoom = document.getElementById("packIconZoom");
    const piReset = document.getElementById("packIconResetBtn");
    const piSave = document.getElementById("savePackIconBtn");
    const piCanvas = document.getElementById("packIconCanvas");
    if (piSrc) {
      piSrc.addEventListener("change", () => {
        packIconState.explicitSelection = piSrc.value || "";
        loadPackIconSource();
      });
    }
    if (piZoom) {
      piZoom.addEventListener("input", () => {
        packIconState.zoom = parseFloat(piZoom.value) || 1.0;
        drawPackIconCanvas();
      });
    }
    if (piReset) {
      piReset.addEventListener("click", () => {
        packIconState.zoom = 1.0;
        packIconState.panX = 0;
        packIconState.panY = 0;
        if (piZoom) piZoom.value = "1";
        drawPackIconCanvas();
      });
    }
    if (piSave) piSave.addEventListener("click", handleSavePackIcon);
    if (piCanvas) {
      piCanvas.addEventListener("pointerdown", (e) => {
        e.preventDefault();
        packIconState.dragging = true;
        packIconState.dragStartX = e.clientX;
        packIconState.dragStartY = e.clientY;
        packIconState.basePanX = packIconState.panX;
        packIconState.basePanY = packIconState.panY;
        try { piCanvas.setPointerCapture(e.pointerId); } catch (_err) {}
      });
      piCanvas.addEventListener("pointermove", (e) => {
        if (!packIconState.dragging) return;
        packIconState.panX = packIconState.basePanX + (e.clientX - packIconState.dragStartX);
        packIconState.panY = packIconState.basePanY + (e.clientY - packIconState.dragStartY);
        drawPackIconCanvas();
      });
      const stopPan = (e) => {
        packIconState.dragging = false;
        try { piCanvas.releasePointerCapture(e.pointerId); } catch (_err) {}
      };
      piCanvas.addEventListener("pointerup", stopPan);
      piCanvas.addEventListener("pointercancel", stopPan);
    }

    document.querySelectorAll("[data-sfx-slot]").forEach((sel) => {
      sel.addEventListener("change", renderPlaysoundCard);
    });

    const psBox = document.getElementById("sfxPlaysoundBox");
    if (psBox) {
      psBox.addEventListener("click", (e) => {
        const cBtn = e.target.closest("[data-copy-cmd]");
        if (!cBtn) return;
        const cmd = cBtn.getAttribute("data-copy-cmd") || "";
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(cmd).then(() => {
            App.toast("Copied /playsound command!", "success");
          }).catch(() => {
            App.toast(cmd, "info");
          });
        } else {
          App.toast(cmd, "info");
        }
      });
    }

    // R2-A Loop Workbench modal & Pointer Event handles
    const loopClose = document.getElementById("loopCloseBtn");
    const loopModal = document.getElementById("loopModal");
    if (loopClose) loopClose.addEventListener("click", closeLoopWorkbench);
    if (loopModal) {
      loopModal.addEventListener("click", (e) => {
        if (e.target === loopModal) closeLoopWorkbench();
      });
    }

    const hearBtn = document.getElementById("loopHearJoinBtn");
    const stopBtn = document.getElementById("loopStopBtn");
    const saveBtn = document.getElementById("loopSaveBtn");
    if (hearBtn) hearBtn.addEventListener("click", handleHearTheJoin);
    if (stopBtn) stopBtn.addEventListener("click", stopLoopPreview);
    if (saveBtn) saveBtn.addEventListener("click", handleSaveLoop);

    const sIn = document.getElementById("loopStartInput");
    const eIn = document.getElementById("loopEndInput");
    const fIn = document.getElementById("loopFadeInput");
    if (sIn) sIn.addEventListener("change", () => { loopState.start = parseFloat(sIn.value); syncLoopUi(); });
    if (eIn) eIn.addEventListener("change", () => { loopState.end = parseFloat(eIn.value); syncLoopUi(); });
    if (fIn) fIn.addEventListener("change", () => { loopState.crossfade = parseFloat(fIn.value); syncLoopUi(); });

    if (loopModal) {
      loopModal.addEventListener("click", (e) => {
        const nudge = e.target.closest("[data-loop-nudge]");
        if (!nudge) return;
        const field = nudge.getAttribute("data-loop-nudge");
        const delta = parseFloat(nudge.getAttribute("data-delta") || "0");
        if (field === "start") loopState.start += delta;
        else if (field === "end") loopState.end += delta;
        else if (field === "crossfade") loopState.crossfade += delta;
        syncLoopUi();
      });
    }

    function wireHandle(handleEl, which) {
      if (!handleEl) return;
      handleEl.addEventListener("pointerdown", (e) => {
        e.preventDefault();
        loopState.activeHandle = which;
        try { handleEl.setPointerCapture(e.pointerId); } catch (_err) {}
      });
      handleEl.addEventListener("pointermove", (e) => {
        if (loopState.activeHandle !== which) return;
        const stage = document.getElementById("loopWaveStage");
        if (!stage) return;
        const rect = stage.getBoundingClientRect();
        const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left) / Math.max(1, rect.width)));
        const sec = ratio * loopState.duration;
        if (which === "start") {
          loopState.start = Math.min(sec, loopState.end - 1.0);
        } else {
          loopState.end = Math.max(sec, loopState.start + 1.0);
        }
        syncLoopUi();
      });
      const endDrag = (e) => {
        if (loopState.activeHandle === which) loopState.activeHandle = "";
        try { handleEl.releasePointerCapture(e.pointerId); } catch (_err) {}
      };
      handleEl.addEventListener("pointerup", endDrag);
      handleEl.addEventListener("pointercancel", endDrag);
      handleEl.addEventListener("keydown", (e) => {
        if (e.key === "ArrowLeft") {
          e.preventDefault();
          if (which === "start") loopState.start -= 0.1;
          else loopState.end -= 0.1;
          syncLoopUi();
        } else if (e.key === "ArrowRight") {
          e.preventDefault();
          if (which === "start") loopState.start += 0.1;
          else loopState.end += 0.1;
          syncLoopUi();
        }
      });
    }

    wireHandle(document.getElementById("loopStartHandle"), "start");
    wireHandle(document.getElementById("loopEndHandle"), "end");
  }

  function syncVaultProjectDropdowns() {
    const selects = document.querySelectorAll("[data-vault-link]");
    selects.forEach((sel) => {
      const current = sel.value;
      const opts = ['<option value="">Link to a YouTube video...</option>'].concat(
        App.state.projects.map((p) => '<option value="' + App.esc(p.id) + '">' + App.esc(p.title) + "</option>")
      );
      sel.innerHTML = opts.join("");
      if (current) sel.value = current;
    });
  }

  App.modules.studio = {
    init() {
      bindEvents();
      bindLoopAndToolEvents();
    },
    onUnlock() {
      loadVoiceFxPresets();
      loadVault();
      loadMilestones();
      loadSoundboard();
      resumeActiveAudioJobs();
    },
    loadVault() {
      loadMilestones();
      loadSoundboard();
      return loadVault();
    },
    loadMilestones,
    loadSoundboard,
    formatSongSheet,
    isVaultItemExpired,
    isVaultItemExpiringSoon3d,
    filterVaultItems,
    sortVaultItems,
    openStudioTool,
    closeStudioTool,
    renderReadyResult,
    openLoopWorkbench,
    syncVaultProjectDropdowns,
    prefillComposer,
    mountWaveformPlayer,
  };
})();
