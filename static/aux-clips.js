/* AUX v2.29 Kid-Simple Hands-On Creator Suite (Strict CSP, Pure DOM, Canvas-2D RGBA Captions) */
(() => {
  "use strict";

  const App = window.AuxApp;
  if (!App) return;

  const CLIP_MAX_SEGMENTS = 5;
  const CLIP_MAX_FILE_BYTES = 256 * 1024 * 1024;
  const CLIP_MAX_VO_BYTES = 16 * 1024 * 1024;
  const CLIP_DEFAULT_CHUNK_BYTES = 4 * 1024 * 1024;
  const CLIP_MAX_SFX_HITS = 8;
  const CLIP_MAX_CAPTIONS = 6;
  const CLIP_MAX_CAPTION_PNG_BYTES = 512 * 1024;
  const CLIP_ALLOWED_EXT_RE = /\.(mp4|webm|mov|m4v)$/i;
  const CLIP_ALLOWED_SPEEDS = [0.5, 1, 2, 4];
  const VO_PRESETS = ["clean", "radio", "cave_echo", "boss"];
  const PIP_CORNERS = ["tl", "tr", "bl", "br"];
  const PIP_SIZES = ["small", "medium", "big"];
  const PIP_BORDERS = ["purple", "teal", "gold", "none"];
  const DEFAULT_BUILTIN_SFX = [
    { preset_id: "boom_drop", label: "Bass Boom", tone: "purple" },
    { preset_id: "level_up", label: "XP Chime", tone: "teal" },
    { preset_id: "clutch_whoosh", label: "Swipe Whoosh", tone: "amber" },
    { preset_id: "coin_ding", label: "Loot Ding", tone: "amber" },
    { preset_id: "oof_hit", label: "Pixel Hit", tone: "purple" },
    { preset_id: "victory_fanfare", label: "GG Fanfare", tone: "teal" },
  ];
  const BUILTIN_SFX_IDS = DEFAULT_BUILTIN_SFX.map((p) => p.preset_id);
  const DEFAULT_CLIP_TEMPLATES = [
    {
      template_id: "boss_clutch_short",
      label: "Boss Clutch Short (9:16)",
      aspect: "9:16",
      zoom: 1.35,
      instant_replay: true,
      sfx_preset: "boom_drop",
      caption_text: "HALF A HEART!",
    },
    {
      template_id: "base_tour",
      label: "Base Tour (16:9)",
      aspect: "16:9",
      zoom: 1.0,
      instant_replay: false,
      sfx_preset: "level_up",
      caption_text: "WELCOME TO MY BASE!",
    },
    {
      template_id: "funny_fail_replay",
      label: "Funny Fail Replay (0.5x)",
      aspect: "9:16",
      zoom: 1.35,
      instant_replay: true,
      sfx_preset: "oof_hit",
      caption_text: "WAIT FOR IT...",
    },
    {
      template_id: "song_drop_video",
      label: "Song Drop (16:9)",
      aspect: "16:9",
      zoom: 1.0,
      instant_replay: false,
      sfx_preset: "victory_fanfare",
      caption_text: "NEW SONG OUT!",
    },
  ];

  const clipState = {
    segments: [],
    selectedIdx: -1,
    activeTool: "clips",
    aspect: "16:9",
    transition: "cut",
    bgmVaultId: "",
    bgmVolume: 0.25,
    voiceDucking: true,
    title: "",
    busy: false,
    abortRequested: false,
    activeUploadId: "",
    // R31: Voice-Over Recorder + Voice FX
    vo: {
      recording: false,
      countingDown: false,
      file: null,
      blobUrl: "",
      vault_id: "",
      preset: "clean",
      offset_sec: 0,
      volume: 1.0,
      kept: false,
      label: "",
    },
    // R31: PiP Facecam / Webcam / Avatar
    pip: {
      recording: false,
      mode: "off",
      corner: "tr",
      size: "medium",
      border: "purple",
      file: null,
      blobUrl: "",
      vault_id: "",
      label: "",
    },
    // R31: Timestamped Soundboard SFX Hits (<= 8)
    sfxHits: [],
    sfxVolume: 0.8,
    // R31: Canvas-2D RGBA Pop Captions (<= 6, PNG overlay)
    captions: [],
    // R31: Optional Read-Only Ask AUX Coach
    coachBusy: false,
    coachAdvice: null,
    // R39: Timeline-to-YouTube Chapters builder
    generatedChaptersText: "",
    generatedChaptersDuration: 0,
    chaptersSaving: false,
    chaptersNote: "",
    // R36: 1-Tap Starter Recipes
    templates: DEFAULT_CLIP_TEMPLATES.slice(),
    activeTemplateId: "",
    capabilities: {
      max_upload_bytes: CLIP_MAX_FILE_BYTES,
      chunk_bytes: CLIP_DEFAULT_CHUNK_BYTES,
      max_segments: CLIP_MAX_SEGMENTS,
      diffuser_nvenc_active: false,
      render_engine: "local_ffmpeg",
      render_engine_label: "Local Fast Render",
    },
    lastResult: null,
  };

  const CLIP_MAX_UNDO = 10;
  const CLIP_DRAFT_KEY = "aux_clip_draft_v1";
  const CLIP_DRAFT_MAX_BYTES = 16384;
  let clipUndoStack = [];
  let clipDraftSaveTimer = 0;
  let clipDraftAvailable = false;
  let nextLocalSegId = 1;
  let nextLocalCueId = 1;
  let activeMicStream = null;
  let activeMicRecorder = null;
  let activeMicChunks = [];
  let activeMicDiscarded = false;
  let activeCountdownTimer = 0;
  let activeCamStream = null;
  let activeCamRecorder = null;
  let activeCamChunks = [];
  let activeCamDiscarded = false;
  let activeSfxAudition = null;

  function clampNum(val, min, max, fallback) {
    const n = Number(val);
    if (!Number.isFinite(n)) return fallback;
    return Math.min(max, Math.max(min, n));
  }

  function round1(n) {
    return Math.round(Number(n || 0) * 10) / 10;
  }

  function formatSecLabel(sec) {
    const s = Math.max(0, Number(sec) || 0);
    const mins = Math.floor(s / 60);
    const rem = s - mins * 60;
    const remStr = rem < 10 ? ("0" + rem.toFixed(1)) : rem.toFixed(1);
    return mins + ":" + remStr;
  }

  function scrubLabel(raw, maxLen) {
    const s = String(raw == null ? "" : raw)
      .replace(/[\u0000-\u001f\u007f]+/g, " ")
      .replace(/[\u2014\u2013]/g, "-")
      .replace(/\s+/g, " ")
      .trim();
    const cap = maxLen || 64;
    return s.length > cap ? (s.slice(0, cap - 3).trimEnd() + "...") : s;
  }

  function isActiveAudioTrack(v) {
    if (!v || typeof v !== "object") return false;
    if (typeof App.isVaultItemActive === "function" && !App.isVaultItemActive(v)) return false;
    const cat = String(v.category || "").toLowerCase();
    const kind = String(v.kind || "").toLowerCase();
    if (
      cat === "thumbnail" ||
      cat === "pack_icon" ||
      cat === "video" ||
      cat === "video_clip" ||
      kind === "thumbnail" ||
      kind === "pack_icon" ||
      kind === "overlay_thumb" ||
      kind === "video" ||
      kind === "video_clip"
    ) {
      return false;
    }
    return true;
  }

  function isActiveVideoClip(v) {
    if (!v || typeof v !== "object") return false;
    if (typeof App.isVaultItemActive === "function" && !App.isVaultItemActive(v)) return false;
    const cat = String(v.category || "").toLowerCase();
    const kind = String(v.kind || "").toLowerCase();
    return cat === "video_clip" || cat === "video" || kind === "video_clip" || kind === "video";
  }

  function isActivePipAsset(v) {
    if (!v || typeof v !== "object") return false;
    if (typeof App.isVaultItemActive === "function" && !App.isVaultItemActive(v)) return false;
    const cat = String(v.category || "").toLowerCase();
    const kind = String(v.kind || "").toLowerCase();
    return (
      cat === "video_clip" ||
      cat === "video" ||
      cat === "thumbnail" ||
      cat === "pack_icon" ||
      kind === "video_clip" ||
      kind === "video" ||
      kind === "thumbnail" ||
      kind === "overlay_thumb" ||
      kind === "pack_icon"
    );
  }

  function isActiveVoiceVaultItem(v) {
    if (!isActiveAudioTrack(v)) return false;
    const cat = String(v.category || "").toLowerCase();
    const kind = String(v.kind || "").toLowerCase();
    return cat === "voice_over" || cat === "voice" || kind === "voice_over" || kind === "voice_intro" || kind === "voice_fx";
  }

  function isActiveStrictSfxItem(v) {
    if (!isActiveAudioTrack(v)) return false;
    const cat = String(v.category || "").toLowerCase();
    const kind = String(v.kind || "").toLowerCase();
    if (cat !== "sfx" && kind !== "sfx") return false;
    if (v.duration_secs !== null && v.duration_secs !== undefined && v.duration_secs !== "") {
      const d = Number(v.duration_secs);
      if (Number.isFinite(d) && d > 10.0) return false;
    }
    return true;
  }

  function getSelectedSegment() {
    if (clipState.selectedIdx < 0 || clipState.selectedIdx >= clipState.segments.length) return null;
    return clipState.segments[clipState.selectedIdx];
  }

  function revokeUrlSafe(url) {
    if (url && String(url).indexOf("blob:") === 0) {
      try { URL.revokeObjectURL(url); } catch (_err) {}
    }
  }

  function isBlobUrlReferenced(url) {
    if (!url || String(url).indexOf("blob:") !== 0) return false;
    if (clipState.segments.some((s) => s && s.blobUrl === url)) return true;
    for (let i = 0; i < clipUndoStack.length; i += 1) {
      const snap = clipUndoStack[i];
      if (snap && Array.isArray(snap.segments) && snap.segments.some((s) => s && s.blobUrl === url)) {
        return true;
      }
    }
    return false;
  }

  function revokeSegmentBlob(seg) {
    if (seg && seg.blobUrl && !isBlobUrlReferenced(seg.blobUrl)) {
      revokeUrlSafe(seg.blobUrl);
      seg.blobUrl = "";
    }
  }

  function cloneSegmentForSnapshot(seg) {
    return {
      localId: seg.localId,
      label: seg.label,
      file: seg.file || null,
      blobUrl: seg.blobUrl || "",
      remoteUrl: seg.remoteUrl || "",
      vault_id: seg.vault_id || "",
      upload_id: seg.upload_id || "",
      duration: seg.duration,
      durationKnown: Boolean(seg.durationKnown),
      in_sec: seg.in_sec,
      out_sec: seg.out_sec,
      speed: seg.speed,
      zoom: seg.zoom,
      instant_replay: Boolean(seg.instant_replay),
    };
  }

  function pushUndoSnapshot(reason) {
    const snap = {
      reason: String(reason || "last edit"),
      segments: clipState.segments.map(cloneSegmentForSnapshot),
      selectedIdx: clipState.selectedIdx,
      sfxHits: clipState.sfxHits.map((h) => Object.assign({}, h)),
      captions: clipState.captions.map((c) => Object.assign({}, c)),
      aspect: clipState.aspect,
      transition: clipState.transition,
      bgmVaultId: clipState.bgmVaultId,
      bgmVolume: clipState.bgmVolume,
      voiceDucking: clipState.voiceDucking,
      voPreset: clipState.vo.preset,
      voOffset: clipState.vo.offset_sec,
      voVolume: clipState.vo.volume,
      voVaultId: clipState.vo.vault_id,
      pipMode: clipState.pip.mode,
      pipCorner: clipState.pip.corner,
      pipSize: clipState.pip.size,
      pipBorder: clipState.pip.border,
      pipVaultId: clipState.pip.vault_id,
      pipLabel: clipState.pip.label,
    };
    clipUndoStack.push(snap);
    if (clipUndoStack.length > CLIP_MAX_UNDO) {
      const evicted = clipUndoStack.shift();
      if (evicted && Array.isArray(evicted.segments)) {
        evicted.segments.forEach((s) => {
          if (s.blobUrl && !isBlobUrlReferenced(s.blobUrl)) revokeUrlSafe(s.blobUrl);
        });
      }
    }
    syncUndoButton();
  }

  function syncUndoButton() {
    const btn = document.getElementById("clipUndoBtn");
    if (!btn) return;
    const count = clipUndoStack.length;
    btn.disabled = count === 0 || clipState.busy;
    btn.textContent = count > 0 ? ("Undo (" + count + ")") : "Undo";
  }

  function undoLastEdit() {
    if (!clipUndoStack.length || clipState.busy) return false;
    const prevSegs = clipState.segments.slice();
    const snap = clipUndoStack.pop();
    clipState.segments = snap.segments.map(cloneSegmentForSnapshot);
    clipState.selectedIdx = snap.selectedIdx;
    clipState.sfxHits = snap.sfxHits.map((h) => Object.assign({}, h));
    clipState.captions = snap.captions.map((c) => Object.assign({}, c));
    clipState.aspect = snap.aspect;
    clipState.transition = snap.transition;
    clipState.bgmVaultId = snap.bgmVaultId;
    clipState.bgmVolume = snap.bgmVolume;
    clipState.voiceDucking = snap.voiceDucking;
    clipState.vo.preset = snap.voPreset;
    clipState.vo.offset_sec = snap.voOffset;
    clipState.vo.volume = snap.voVolume;
    clipState.vo.vault_id = snap.voVaultId;
    clipState.pip.mode = snap.pipMode;
    clipState.pip.corner = snap.pipCorner;
    clipState.pip.size = snap.pipSize;
    clipState.pip.border = snap.pipBorder;
    clipState.pip.vault_id = snap.pipVaultId;
    clipState.pip.label = snap.pipLabel;
    prevSegs.forEach((s) => {
      if (s.blobUrl && !isBlobUrlReferenced(s.blobUrl)) revokeUrlSafe(s.blobUrl);
    });
    syncUndoButton();
    renderClipStudioUi({ reloadVideo: true });
    App.toast("Undid " + snap.reason + "!", "info");
    return true;
  }

  /* ========================
     R37: CLIP STUDIO DRAFT AUTO-SAVE & MOM'S-HOUSE RELOAD RESUME (<= 16 KiB, zero base64/blob)
     ======================== */
  function utf8ByteLength(str) {
    try {
      if (typeof TextEncoder === "function") {
        return new TextEncoder().encode(str).length;
      }
    } catch (_err) {}
    return String(str || "").length * 2;
  }

  function isCurrentEditorNonEmpty() {
    return (
      clipState.segments.length > 0 ||
      clipState.sfxHits.length > 0 ||
      clipState.captions.length > 0 ||
      Boolean(clipState.vo.vault_id || (clipState.vo.file && clipState.vo.kept)) ||
      Boolean(clipState.bgmVaultId) ||
      (clipState.pip.mode !== "off" && Boolean(clipState.pip.vault_id || clipState.pip.file))
    );
  }

  function isDraftMeaningful(d) {
    if (!d || typeof d !== "object") return false;
    return (
      (Array.isArray(d.segments) && d.segments.length > 0) ||
      Number(d.local_only_clip_count || 0) > 0 ||
      (Array.isArray(d.sfx_hits) && d.sfx_hits.length > 0) ||
      (Array.isArray(d.captions) && d.captions.length > 0) ||
      Boolean(d.vo && d.vo.vault_id) ||
      Boolean(d.bgm_vault_id) ||
      Boolean(d.pip && d.pip.mode && d.pip.mode !== "off" && d.pip.vault_id)
    );
  }

  function buildClipDraftObject() {
    const titleInp = document.getElementById("clipTitleInput");
    const rawTitle = (titleInp ? titleInp.value : clipState.title) || "";
    const vaultSegs = [];
    let localOnlyCount = 0;
    clipState.segments.slice(0, CLIP_MAX_SEGMENTS).forEach((seg) => {
      if (seg && seg.vault_id) {
        vaultSegs.push({
          vault_id: String(seg.vault_id),
          label: scrubLabel(seg.label || seg.vault_id, 42),
          in_sec: round1(clampNum(seg.in_sec, 0, 600, 0)),
          out_sec: round1(clampNum(seg.out_sec, 0.2, 600, 10)),
          speed: CLIP_ALLOWED_SPEEDS.indexOf(seg.speed) !== -1 ? seg.speed : 1,
          zoom: seg.zoom > 1.01 ? 1.35 : 1.0,
          instant_replay: Boolean(seg.instant_replay),
        });
      } else if (seg && seg.file) {
        localOnlyCount += 1;
      }
    });

    const pipVaultId = clipState.pip.vault_id ? String(clipState.pip.vault_id) : "";
    const pipMode = pipVaultId && (clipState.pip.mode === "corner" || clipState.pip.mode === "shorts_split")
      ? clipState.pip.mode
      : "off";

    const sfxHits = [];
    clipState.sfxHits.slice(0, CLIP_MAX_SFX_HITS).forEach((h) => {
      if (!h) return;
      if (h.preset_id && BUILTIN_SFX_IDS.indexOf(h.preset_id) !== -1) {
        sfxHits.push({
          preset_id: String(h.preset_id),
          vault_id: "",
          label: scrubLabel(h.label || h.preset_id, 36),
          at_sec: round1(clampNum(h.at_sec, 0, 300, 0)),
          volume: round1(clampNum(h.volume, 0.1, 1.2, 0.8) * 10) / 10,
        });
      } else if (h.vault_id) {
        sfxHits.push({
          preset_id: "",
          vault_id: String(h.vault_id),
          label: scrubLabel(h.label || h.vault_id, 36),
          at_sec: round1(clampNum(h.at_sec, 0, 300, 0)),
          volume: round1(clampNum(h.volume, 0.1, 1.2, 0.8) * 10) / 10,
        });
      }
    });

    const captions = clipState.captions.slice(0, CLIP_MAX_CAPTIONS).map((c) => ({
      text: scrubLabel(c.text, 42),
      start_sec: round1(clampNum(c.start_sec, 0, 299.5, 0)),
      end_sec: round1(clampNum(c.end_sec, (c.start_sec || 0) + 0.5, 300, (c.start_sec || 0) + 2.5)),
    }));

    return {
      v: 1,
      saved_at: Date.now(),
      title: scrubLabel(rawTitle, 100),
      aspect: clipState.aspect === "9:16" ? "9:16" : "16:9",
      transition: clipState.transition === "fade" ? "fade" : "cut",
      active_template_id: scrubLabel(clipState.activeTemplateId || "", 40),
      bgm_vault_id: String(clipState.bgmVaultId || ""),
      bgm_volume: round1(clampNum(clipState.bgmVolume, 0, 1, 0.25) * 10) / 10,
      voice_ducking: Boolean(clipState.voiceDucking),
      sfx_volume: round1(clampNum(clipState.sfxVolume, 0.1, 1.2, 0.8) * 10) / 10,
      local_only_clip_count: localOnlyCount,
      segments: vaultSegs,
      vo: {
        vault_id: String(clipState.vo.vault_id || ""),
        preset: VO_PRESETS.indexOf(clipState.vo.preset) !== -1 ? clipState.vo.preset : "clean",
        offset_sec: round1(clampNum(clipState.vo.offset_sec, 0, 300, 0)),
        volume: round1(clampNum(clipState.vo.volume, 0.2, 1.5, 1.0) * 10) / 10,
      },
      pip: {
        mode: pipMode,
        corner: PIP_CORNERS.indexOf(clipState.pip.corner) !== -1 ? clipState.pip.corner : "tr",
        size: PIP_SIZES.indexOf(clipState.pip.size) !== -1 ? clipState.pip.size : "medium",
        border: PIP_BORDERS.indexOf(clipState.pip.border) !== -1 ? clipState.pip.border : "purple",
        vault_id: pipVaultId,
        label: pipVaultId ? scrubLabel(clipState.pip.label || "", 36) : "",
      },
      sfx_hits: sfxHits,
      captions,
    };
  }

  function syncDraftSavedPill(show) {
    const pill = document.getElementById("clipDraftPill");
    if (pill) pill.classList.toggle("hidden", !show);
  }

  function clearStoredDraft() {
    if (clipDraftSaveTimer) {
      window.clearTimeout(clipDraftSaveTimer);
      clipDraftSaveTimer = 0;
    }
    try {
      window.localStorage.removeItem(CLIP_DRAFT_KEY);
    } catch (_err) {}
    clipDraftAvailable = false;
    syncDraftSavedPill(false);
  }

  function saveClipDraftNow() {
    if (clipDraftSaveTimer) {
      window.clearTimeout(clipDraftSaveTimer);
      clipDraftSaveTimer = 0;
    }
    const draft = buildClipDraftObject();
    if (!isDraftMeaningful(draft)) {
      if (!clipDraftAvailable) {
        clearStoredDraft();
      }
      return false;
    }
    const raw = JSON.stringify(draft);
    if (utf8ByteLength(raw) > CLIP_DRAFT_MAX_BYTES) {
      return false;
    }
    try {
      window.localStorage.setItem(CLIP_DRAFT_KEY, raw);
      clipDraftAvailable = true;
      syncDraftSavedPill(true);
      return true;
    } catch (_err) {
      return false;
    }
  }

  function scheduleDraftSave() {
    if (!isCurrentEditorNonEmpty()) return;
    if (clipDraftSaveTimer) window.clearTimeout(clipDraftSaveTimer);
    clipDraftSaveTimer = window.setTimeout(() => {
      clipDraftSaveTimer = 0;
      saveClipDraftNow();
    }, 400);
  }

  function readValidatedDraft() {
    let raw = "";
    try {
      raw = window.localStorage.getItem(CLIP_DRAFT_KEY) || "";
    } catch (_err) {
      return null;
    }
    if (!raw || utf8ByteLength(raw) > CLIP_DRAFT_MAX_BYTES) {
      if (raw) clearStoredDraft();
      return null;
    }
    let parsed;
    try {
      parsed = JSON.parse(raw);
    } catch (_err) {
      clearStoredDraft();
      return null;
    }
    if (!parsed || typeof parsed !== "object" || parsed.v !== 1) {
      clearStoredDraft();
      return null;
    }

    const segments = [];
    if (Array.isArray(parsed.segments)) {
      parsed.segments.slice(0, CLIP_MAX_SEGMENTS).forEach((s) => {
        if (!s || typeof s !== "object" || !s.vault_id) return;
        const vid = scrubLabel(s.vault_id, 80);
        if (!vid) return;
        const inSec = round1(clampNum(s.in_sec, 0, 599.8, 0));
        const outSec = round1(clampNum(s.out_sec, inSec + 0.2, 600, Math.max(inSec + 0.2, 10)));
        const speed = CLIP_ALLOWED_SPEEDS.indexOf(Number(s.speed)) !== -1 ? Number(s.speed) : 1;
        segments.push({
          vault_id: vid,
          label: scrubLabel(s.label || vid, 42),
          in_sec: inSec,
          out_sec: outSec,
          speed,
          zoom: Number(s.zoom) > 1.01 ? 1.35 : 1.0,
          instant_replay: Boolean(s.instant_replay),
        });
      });
    }

    const rawVo = parsed.vo && typeof parsed.vo === "object" ? parsed.vo : {};
    const vo = {
      vault_id: rawVo.vault_id ? scrubLabel(rawVo.vault_id, 80) : "",
      preset: VO_PRESETS.indexOf(String(rawVo.preset || "")) !== -1 ? String(rawVo.preset) : "clean",
      offset_sec: round1(clampNum(rawVo.offset_sec, 0, 300, 0)),
      volume: round1(clampNum(rawVo.volume, 0.2, 1.5, 1.0) * 10) / 10,
    };

    const rawPip = parsed.pip && typeof parsed.pip === "object" ? parsed.pip : {};
    const pipVid = rawPip.vault_id ? scrubLabel(rawPip.vault_id, 80) : "";
    const pipMode = pipVid && (rawPip.mode === "corner" || rawPip.mode === "shorts_split") ? rawPip.mode : "off";
    const pip = {
      mode: pipMode,
      corner: PIP_CORNERS.indexOf(String(rawPip.corner || "")) !== -1 ? String(rawPip.corner) : "tr",
      size: PIP_SIZES.indexOf(String(rawPip.size || "")) !== -1 ? String(rawPip.size) : "medium",
      border: PIP_BORDERS.indexOf(String(rawPip.border || "")) !== -1 ? String(rawPip.border) : "purple",
      vault_id: pipVid,
      label: pipVid ? scrubLabel(rawPip.label || "", 36) : "",
    };

    const sfxHits = [];
    if (Array.isArray(parsed.sfx_hits)) {
      parsed.sfx_hits.slice(0, CLIP_MAX_SFX_HITS).forEach((h) => {
        if (!h || typeof h !== "object") return;
        const pid = String(h.preset_id || "");
        const vid = h.vault_id ? scrubLabel(h.vault_id, 80) : "";
        if (pid && BUILTIN_SFX_IDS.indexOf(pid) !== -1) {
          sfxHits.push({
            preset_id: pid,
            vault_id: "",
            label: scrubLabel(h.label || pid, 36),
            at_sec: round1(clampNum(h.at_sec, 0, 300, 0)),
            volume: round1(clampNum(h.volume, 0.1, 1.2, 0.8) * 10) / 10,
          });
        } else if (vid) {
          sfxHits.push({
            preset_id: "",
            vault_id: vid,
            label: scrubLabel(h.label || vid, 36),
            at_sec: round1(clampNum(h.at_sec, 0, 300, 0)),
            volume: round1(clampNum(h.volume, 0.1, 1.2, 0.8) * 10) / 10,
          });
        }
      });
    }

    const captions = [];
    if (Array.isArray(parsed.captions)) {
      parsed.captions.slice(0, CLIP_MAX_CAPTIONS).forEach((c) => {
        if (!c || typeof c !== "object") return;
        const txt = scrubLabel(c.text, 42);
        if (!txt) return;
        const st = round1(clampNum(c.start_sec, 0, 299.5, 0));
        const en = round1(clampNum(c.end_sec, st + 0.5, 300, st + 2.5));
        captions.push({ text: txt, start_sec: st, end_sec: en });
      });
    }

    const clean = {
      v: 1,
      saved_at: Number(parsed.saved_at) || 0,
      title: scrubLabel(parsed.title || "", 100),
      aspect: parsed.aspect === "9:16" ? "9:16" : "16:9",
      transition: parsed.transition === "fade" ? "fade" : "cut",
      active_template_id: scrubLabel(parsed.active_template_id || "", 40),
      bgm_vault_id: parsed.bgm_vault_id ? scrubLabel(parsed.bgm_vault_id, 80) : "",
      bgm_volume: round1(clampNum(parsed.bgm_volume, 0, 1, 0.25) * 10) / 10,
      voice_ducking: parsed.voice_ducking !== false,
      sfx_volume: round1(clampNum(parsed.sfx_volume, 0.1, 1.2, 0.8) * 10) / 10,
      local_only_clip_count: Math.max(0, Math.min(CLIP_MAX_SEGMENTS, Math.floor(Number(parsed.local_only_clip_count) || 0))),
      segments,
      vo,
      pip,
      sfx_hits: sfxHits,
      captions,
    };
    return isDraftMeaningful(clean) ? clean : null;
  }

  function pruneDraftAgainstVault(draft) {
    const vaultMap = new Map((Array.isArray(App.state.vaultItems) ? App.state.vaultItems : []).map((v) => [v.id, v]));
    let prunedCount = 0;

    const keptSegs = [];
    draft.segments.forEach((s) => {
      const v = vaultMap.get(s.vault_id);
      if (v && isActiveVideoClip(v)) {
        const dur = clampNum(v.duration_secs, 1, 600, Math.max(s.out_sec, 10));
        const url = (v.urls && (v.urls.mp4 || v.urls.stream)) ||
          ("/api/aux/vault/" + encodeURIComponent(v.id) + "/download?fmt=mp4&inline=1");
        keptSegs.push({
          localId: "seg_" + (nextLocalSegId++),
          label: scrubLabel(s.label || v.title || v.id, 42),
          file: null,
          blobUrl: "",
          remoteUrl: url,
          vault_id: v.id,
          upload_id: "",
          duration: dur,
          durationKnown: Boolean(v.duration_secs),
          in_sec: Math.min(s.in_sec, Math.max(0, dur - 0.2)),
          out_sec: Math.min(s.out_sec, dur),
          speed: s.speed,
          zoom: s.zoom,
          instant_replay: s.instant_replay,
        });
      } else {
        prunedCount += 1;
      }
    });

    let bgmId = draft.bgm_vault_id;
    if (bgmId) {
      const v = vaultMap.get(bgmId);
      if (!v || !isActiveAudioTrack(v)) {
        bgmId = "";
        prunedCount += 1;
      }
    }

    let voId = draft.vo.vault_id;
    if (voId) {
      const v = vaultMap.get(voId);
      if (!v || !isActiveVoiceVaultItem(v)) {
        voId = "";
        prunedCount += 1;
      }
    }

    let pipMode = draft.pip.mode;
    let pipId = draft.pip.vault_id;
    let pipLabel = draft.pip.label;
    if (pipId) {
      const v = vaultMap.get(pipId);
      if (!v || !isActivePipAsset(v)) {
        pipId = "";
        pipLabel = "";
        pipMode = "off";
        prunedCount += 1;
      }
    } else if (pipMode !== "off") {
      pipMode = "off";
    }

    const keptSfx = [];
    draft.sfx_hits.forEach((h) => {
      if (h.preset_id && BUILTIN_SFX_IDS.indexOf(h.preset_id) !== -1) {
        keptSfx.push({
          id: "sfx_" + (nextLocalCueId++),
          preset_id: h.preset_id,
          label: h.label,
          at_sec: h.at_sec,
          volume: h.volume,
        });
      } else if (h.vault_id) {
        const v = vaultMap.get(h.vault_id);
        if (v && isActiveStrictSfxItem(v)) {
          keptSfx.push({
            id: "sfx_" + (nextLocalCueId++),
            vault_id: v.id,
            label: scrubLabel(h.label || v.title || v.id, 36),
            at_sec: h.at_sec,
            volume: h.volume,
          });
        } else {
          prunedCount += 1;
        }
      }
    });

    const keptCaps = draft.captions.map((c) => ({
      id: "cap_" + (nextLocalCueId++),
      text: c.text,
      start_sec: c.start_sec,
      end_sec: c.end_sec,
    }));

    return {
      prunedCount,
      localOnlyCount: draft.local_only_clip_count,
      title: draft.title,
      aspect: draft.aspect,
      transition: draft.transition,
      active_template_id: draft.active_template_id,
      bgm_vault_id: bgmId,
      bgm_volume: draft.bgm_volume,
      voice_ducking: draft.voice_ducking,
      sfx_volume: draft.sfx_volume,
      segments: keptSegs,
      vo: { vault_id: voId, preset: draft.vo.preset, offset_sec: draft.vo.offset_sec, volume: draft.vo.volume },
      pip: { mode: pipMode, corner: draft.pip.corner, size: draft.pip.size, border: draft.pip.border, vault_id: pipId, label: pipLabel },
      sfx_hits: keptSfx,
      captions: keptCaps,
    };
  }

  function syncDraftResumeBar() {
    const bar = document.getElementById("clipDraftResumeBar");
    if (!bar) return;
    bar.textContent = "";

    const draft = readValidatedDraft();
    clipDraftAvailable = Boolean(draft);
    syncDraftSavedPill(clipDraftAvailable);

    if (!draft || isCurrentEditorNonEmpty()) {
      bar.classList.add("hidden");
      syncTrimBarVisibility();
      return;
    }

    bar.classList.remove("hidden");
    const msg = document.createElement("span");
    msg.className = "helper-note";
    const parts = [];
    if (draft.segments.length) parts.push(draft.segments.length + " clip" + (draft.segments.length === 1 ? "" : "s"));
    if (draft.sfx_hits.length) parts.push(draft.sfx_hits.length + " SFX");
    if (draft.captions.length) parts.push(draft.captions.length + " caption" + (draft.captions.length === 1 ? "" : "s"));
    msg.textContent = "Last edit saved" + (parts.length ? (" (" + parts.join(", ") + ")") : "") + ". Pick up where you left off?";

    const actions = document.createElement("div");
    actions.className = "clip-draft-resume-actions";

    const resumeBtn = document.createElement("button");
    resumeBtn.type = "button";
    resumeBtn.id = "clipResumeDraftBtn";
    resumeBtn.className = "btn btn-teal btn-sm";
    resumeBtn.textContent = "Resume Last Edit";
    resumeBtn.addEventListener("click", () => resumeSavedDraft());

    const discardBtn = document.createElement("button");
    discardBtn.type = "button";
    discardBtn.id = "clipDiscardDraftBtn";
    discardBtn.className = "btn btn-ghost btn-sm";
    discardBtn.textContent = "Clear Project";
    discardBtn.addEventListener("click", () => {
      clearStoredDraft();
      syncDraftResumeBar();
      App.toast("Saved draft cleared.", "info");
    });

    actions.appendChild(resumeBtn);
    actions.appendChild(discardBtn);
    bar.appendChild(msg);
    bar.appendChild(actions);
    syncTrimBarVisibility();
  }

  function resumeSavedDraft() {
    const raw = readValidatedDraft();
    if (!raw) {
      syncDraftResumeBar();
      return false;
    }
    const restored = pruneDraftAgainstVault(raw);
    clipState.segments = restored.segments;
    clipState.selectedIdx = restored.segments.length ? 0 : -1;
    clipState.title = restored.title;
    clipState.aspect = restored.aspect;
    clipState.transition = restored.transition;
    clipState.activeTemplateId = restored.active_template_id;
    clipState.bgmVaultId = restored.bgm_vault_id;
    clipState.bgmVolume = restored.bgm_volume;
    clipState.voiceDucking = restored.voice_ducking;
    clipState.sfxVolume = restored.sfx_volume;
    clipState.vo.vault_id = restored.vo.vault_id;
    clipState.vo.preset = restored.vo.preset;
    clipState.vo.offset_sec = restored.vo.offset_sec;
    clipState.vo.volume = restored.vo.volume;
    clipState.pip.mode = restored.pip.mode;
    clipState.pip.corner = restored.pip.corner;
    clipState.pip.size = restored.pip.size;
    clipState.pip.border = restored.pip.border;
    clipState.pip.vault_id = restored.pip.vault_id;
    clipState.pip.label = restored.pip.label;
    clipState.sfxHits = restored.sfx_hits;
    clipState.captions = restored.captions;

    const titleInp = document.getElementById("clipTitleInput");
    if (titleInp) titleInp.value = restored.title;
    syncVaultMedia();
    syncDraftResumeBar();
    renderClipStudioUi({ reloadVideo: true });
    saveClipDraftNow();

    if (restored.localOnlyCount > 0) {
      App.toast(
        "Your SFX, captions & Vault clips are back! Re-pick " + restored.localOnlyCount + " device clip(s) if needed.",
        "info"
      );
    } else if (restored.prunedCount > 0) {
      App.toast("Last edit resumed! Cleaned up " + restored.prunedCount + " expired Vault item(s).", "info");
    } else {
      App.toast("Last edit resumed! Ready to keep creating!", "success");
    }
    return true;
  }

  function clearProjectWork() {
    if (clipState.busy) return;
    stopAllCaptureHardware(true);
    pausePreviewMedia();
    if (isCurrentEditorNonEmpty()) {
      pushUndoSnapshot("clearing project");
    }
    clearStoredDraft();
    clipState.segments = [];
    clipState.selectedIdx = -1;
    clipState.title = "";
    clipState.aspect = "16:9";
    clipState.transition = "cut";
    clipState.activeTemplateId = "";
    clipState.bgmVaultId = "";
    clipState.vo.vault_id = "";
    clipState.vo.preset = "clean";
    clipState.vo.offset_sec = 0;
    clipState.vo.volume = 1.0;
    clipState.pip.mode = "off";
    clipState.pip.vault_id = "";
    clipState.pip.label = "";
    clipState.sfxHits = [];
    clipState.captions = [];
    clipState.generatedChaptersText = "";
    clipState.generatedChaptersDuration = 0;
    clipState.chaptersNote = "";
    clipState.lastResult = null;
    const titleInp = document.getElementById("clipTitleInput");
    if (titleInp) titleInp.value = "";
    renderBuildResult(null);
    renderChaptersBuilderPanel();
    syncVaultMedia();
    syncDraftResumeBar();
    renderClipStudioUi({ reloadVideo: true });
    App.toast("Project cleared! Ready for a fresh video.", "info");
  }

  // HARD PRIVACY GUARD: stop every active mic & webcam track immediately!
  function stopMicHardware(discardTake) {
    if (discardTake) activeMicDiscarded = true;
    if (activeCountdownTimer) {
      window.clearTimeout(activeCountdownTimer);
      activeCountdownTimer = 0;
    }
    clipState.vo.countingDown = false;
    const cdEl = document.getElementById("clipRecCountdown");
    if (cdEl) {
      cdEl.textContent = "";
      cdEl.classList.add("hidden");
    }
    if (activeMicRecorder) {
      if (discardTake) {
        activeMicRecorder.ondataavailable = null;
        activeMicRecorder.onstop = null;
      }
      if (activeMicRecorder.state !== "inactive") {
        try { activeMicRecorder.stop(); } catch (_err) {}
      }
    }
    activeMicRecorder = null;
    if (activeMicStream) {
      try {
        activeMicStream.getTracks().forEach((t) => {
          try { t.stop(); } catch (_err) {}
        });
      } catch (_err) {}
      activeMicStream = null;
    }
    clipState.vo.recording = false;
    if (discardTake) {
      activeMicChunks = [];
      revokeUrlSafe(clipState.vo.blobUrl);
      clipState.vo.blobUrl = "";
      clipState.vo.file = null;
      clipState.vo.kept = false;
    }
  }

  function stopCamHardware(discardTake) {
    if (discardTake) activeCamDiscarded = true;
    if (activeCamRecorder) {
      if (discardTake) {
        activeCamRecorder.ondataavailable = null;
        activeCamRecorder.onstop = null;
      }
      if (activeCamRecorder.state !== "inactive") {
        try { activeCamRecorder.stop(); } catch (_err) {}
      }
    }
    activeCamRecorder = null;
    if (activeCamStream) {
      try {
        activeCamStream.getTracks().forEach((t) => {
          try { t.stop(); } catch (_err) {}
        });
      } catch (_err) {}
      activeCamStream = null;
    }
    const camLive = document.getElementById("clipCamLiveVideo");
    if (camLive) {
      try { camLive.pause(); } catch (_err) {}
      camLive.srcObject = null;
      camLive.classList.add("hidden");
    }
    clipState.pip.recording = false;
    if (discardTake) {
      activeCamChunks = [];
      revokeUrlSafe(clipState.pip.blobUrl);
      clipState.pip.blobUrl = "";
      clipState.pip.file = null;
    }
  }

  function stopAllCaptureHardware(discardTakes) {
    stopMicHardware(Boolean(discardTakes));
    stopCamHardware(Boolean(discardTakes));
  }

  function pausePreviewMedia() {
    const vid = document.getElementById("clipPreviewVideo");
    const aud = document.getElementById("clipBgmAudio");
    const voAud = document.getElementById("clipVoPreviewAudio");
    if (vid) { try { vid.pause(); } catch (_err) {} }
    if (aud) { try { aud.pause(); } catch (_err) {} }
    if (voAud) { try { voAud.pause(); } catch (_err) {} }
    if (activeSfxAudition) {
      try { activeSfxAudition.pause(); } catch (_err) {}
      activeSfxAudition = null;
    }
  }

  function negotiateMime(candidates) {
    if (typeof window.MediaRecorder !== "function" || typeof window.MediaRecorder.isTypeSupported !== "function") {
      return "";
    }
    for (let i = 0; i < candidates.length; i += 1) {
      try {
        if (window.MediaRecorder.isTypeSupported(candidates[i])) {
          return candidates[i];
        }
      } catch (_err) {}
    }
    return "";
  }

  function setStatus(msg, tone) {
    const el = document.getElementById("clipStudioStatus");
    if (!el) return;
    const text = String(msg || "").trim();
    if (!text) {
      el.textContent = "";
      el.className = "clip-status-banner hidden";
      return;
    }
    el.textContent = text;
    el.className = "clip-status-banner" + (tone ? (" is-" + tone) : "");
  }

  function setProgress(pct, label) {
    const wrap = document.getElementById("clipProgressWrap");
    const fill = document.getElementById("clipProgressFill");
    const txt = document.getElementById("clipProgressLabel");
    if (!wrap) return;
    if (pct === null || pct === undefined) {
      wrap.classList.add("hidden");
      if (fill) fill.value = 0;
      if (txt) txt.textContent = "";
      return;
    }
    wrap.classList.remove("hidden");
    const safePct = Math.round(clampNum(pct, 0, 100, 0));
    if (fill) fill.value = safePct;
    if (txt) txt.textContent = String(label || (safePct + "%"));
  }

  async function loadCapabilities() {
    const res = await App.api("/api/aux/clips/capabilities", { allow401: true });
    if (res.ok && res.data) {
      clipState.capabilities = Object.assign({}, clipState.capabilities, {
        max_upload_bytes: Number(res.data.max_upload_bytes || CLIP_MAX_FILE_BYTES),
        max_voice_over_bytes: Number(res.data.max_voice_over_bytes || CLIP_MAX_VO_BYTES),
        chunk_bytes: Number(res.data.chunk_bytes || CLIP_DEFAULT_CHUNK_BYTES),
        max_segments: Number(res.data.max_segments || CLIP_MAX_SEGMENTS),
        max_sfx_hits: Number(res.data.max_sfx_hits || CLIP_MAX_SFX_HITS),
        max_captions: Number(res.data.max_captions || CLIP_MAX_CAPTIONS),
        max_caption_png_bytes: Number(res.data.max_caption_png_bytes || CLIP_MAX_CAPTION_PNG_BYTES),
        diffuser_nvenc_active: Boolean(res.data.diffuser_nvenc_active),
        render_engine: String(res.data.render_engine || "local_ffmpeg"),
        render_engine_label: String(
          res.data.render_engine_label ||
          (res.data.diffuser_nvenc_active ? "Diffuser NVENC Turbo Ready" : "Local Fast Render")
        ),
        builtin_sfx: Array.isArray(res.data.builtin_sfx) ? res.data.builtin_sfx : null,
      });
      renderBuiltinSfxPads();
    }
    syncCapabilitiesBadge();
  }

  function sanitizeTemplateList(rawList) {
    if (!Array.isArray(rawList) || !rawList.length) return DEFAULT_CLIP_TEMPLATES.slice();
    const out = [];
    rawList.slice(0, 8).forEach((t) => {
      if (!t || typeof t !== "object") return;
      const tid = scrubLabel(t.template_id || t.id || "", 40);
      const label = scrubLabel(t.label || "", 48);
      if (!tid || !label) return;
      const aspect = t.aspect === "9:16" ? "9:16" : "16:9";
      const zoom = Number(t.zoom) > 1.05 ? 1.35 : 1.0;
      const instantReplay = Boolean(t.instant_replay);
      const sfxPreset = BUILTIN_SFX_IDS.indexOf(String(t.sfx_preset || "")) !== -1 ? String(t.sfx_preset) : "";
      const captionText = scrubLabel(t.caption_text || "", 42);
      out.push({
        template_id: tid,
        label,
        aspect,
        zoom,
        instant_replay: instantReplay,
        sfx_preset: sfxPreset,
        caption_text: captionText,
      });
    });
    return out.length ? out : DEFAULT_CLIP_TEMPLATES.slice();
  }

  async function loadTemplates() {
    const res = await App.api("/api/aux/clips/templates", { allow401: true });
    if (res.ok && res.data && Array.isArray(res.data.templates)) {
      clipState.templates = sanitizeTemplateList(res.data.templates);
    }
    renderRecipeStrip();
  }

  function applyClipTemplate(tpl) {
    if (!tpl || typeof tpl !== "object" || clipState.busy) return false;
    pushUndoSnapshot("starter recipe");

    // NEVER delete or alter Creator's uploaded clips!
    clipState.aspect = tpl.aspect === "9:16" ? "9:16" : "16:9";
    if (clipState.aspect !== "9:16" && clipState.pip.mode === "shorts_split") {
      clipState.pip.mode = "corner";
    }

    const seg = getSelectedSegment();
    if (seg) {
      seg.zoom = Number(tpl.zoom) > 1.05 ? 1.35 : 1.0;
      seg.instant_replay = Boolean(tpl.instant_replay);
    }

    const vid = document.getElementById("clipPreviewVideo");
    const curT = round1(clampNum(vid && Number.isFinite(vid.currentTime) ? vid.currentTime : 0, 0, 297.5, 0));

    const maxSfx = clipState.capabilities.max_sfx_hits || CLIP_MAX_SFX_HITS;
    if (tpl.sfx_preset && BUILTIN_SFX_IDS.indexOf(tpl.sfx_preset) !== -1 && clipState.sfxHits.length < maxSfx) {
      const spec = DEFAULT_BUILTIN_SFX.find((p) => p.preset_id === tpl.sfx_preset);
      clipState.sfxHits.push({
        id: "sfx_" + (nextLocalCueId++),
        preset_id: tpl.sfx_preset,
        label: scrubLabel((spec && spec.label) || tpl.sfx_preset, 36),
        at_sec: curT,
        volume: round1(clampNum(clipState.sfxVolume, 0.1, 1.2, 0.8) * 10) / 10,
      });
      playBuiltinSfxPreview(tpl.sfx_preset);
    }

    const maxCaps = clipState.capabilities.max_captions || CLIP_MAX_CAPTIONS;
    if (tpl.caption_text && clipState.captions.length < maxCaps) {
      clipState.captions.push({
        id: "cap_" + (nextLocalCueId++),
        text: scrubLabel(tpl.caption_text, 42),
        start_sec: curT,
        end_sec: round1(clampNum(curT + 2.5, curT + 0.5, 300, curT + 2.5)),
      });
    }

    clipState.activeTemplateId = tpl.template_id;
    renderRecipeStrip();
    renderClipStudioUi({ reloadVideo: false });
    App.toast("Applied " + tpl.label + "! Tap Undo anytime.", "success");
    return true;
  }

  function renderRecipeStrip() {
    const strip = document.getElementById("clipRecipeStrip");
    if (!strip) return;
    strip.textContent = "";
    const list = Array.isArray(clipState.templates) && clipState.templates.length
      ? clipState.templates
      : DEFAULT_CLIP_TEMPLATES;
    list.forEach((tpl) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "clip-recipe-pill" + (clipState.activeTemplateId === tpl.template_id ? " is-applied" : "");
      btn.setAttribute("data-clip-template", tpl.template_id);
      btn.textContent = tpl.label;
      btn.addEventListener("click", () => applyClipTemplate(tpl));
      strip.appendChild(btn);
    });
  }

  function syncCapabilitiesBadge() {
    const el = document.getElementById("clipEnginePill");
    if (!el) return;
    const isTurbo = Boolean(clipState.capabilities.diffuser_nvenc_active);
    const label = scrubLabel(
      clipState.capabilities.render_engine_label ||
      (isTurbo ? "Diffuser NVENC Turbo Ready" : "Local Fast Render"),
      40
    );
    el.textContent = label;
    el.className = isTurbo ? "status-pill status-teal" : "status-pill status-purple";
  }

  function populateSelect(sel, items, emptyLabel, prevVal, allowNone) {
    if (!sel) return "";
    sel.textContent = "";
    if (allowNone) {
      const opt = document.createElement("option");
      opt.value = "";
      opt.textContent = emptyLabel;
      sel.appendChild(opt);
    } else if (!items.length) {
      const opt = document.createElement("option");
      opt.value = "";
      opt.textContent = emptyLabel;
      sel.appendChild(opt);
      return "";
    }
    items.forEach((v) => {
      const opt = document.createElement("option");
      opt.value = v.id;
      const base = v.title || v.id;
      opt.textContent = v.pinned === true ? ("(Pinned) " + base) : base;
      sel.appendChild(opt);
    });
    if (prevVal && items.some((v) => v.id === prevVal)) {
      sel.value = prevVal;
      return prevVal;
    }
    if (!allowNone && items.length) {
      sel.value = items[0].id;
      return items[0].id;
    }
    sel.value = "";
    return "";
  }

  function syncVaultMedia() {
    const items = Array.isArray(App.state.vaultItems) ? App.state.vaultItems : [];
    const sortFn = typeof App.sortPinnedFirst === "function" ? App.sortPinnedFirst : (x) => x;

    // 1. Vault BGM song picker
    const bgmSel = document.getElementById("clipBgmSelect");
    const songs = sortFn(items.filter(isActiveAudioTrack));
    clipState.bgmVaultId = populateSelect(
      bgmSel,
      songs,
      "No background music (keep gameplay sound)",
      clipState.bgmVaultId || (bgmSel ? bgmSel.value : ""),
      true
    );
    syncBgmAudioSource();

    // 2. Vault video clip picker (strictly video_clip / video)
    const vaultClipSel = document.getElementById("clipVaultPicker");
    const vids = sortFn(items.filter(isActiveVideoClip));
    populateSelect(
      vaultClipSel,
      vids,
      "Pick a saved Vault video...",
      vaultClipSel ? vaultClipSel.value : "",
      false
    );

    // 3. R31 Vault Voice-Over picker
    const voSel = document.getElementById("clipVoVaultSelect");
    const voices = sortFn(items.filter(isActiveVoiceVaultItem));
    const chosenVo = populateSelect(
      voSel,
      voices,
      "None (or record live with mic above)",
      clipState.vo.vault_id || (voSel ? voSel.value : ""),
      true
    );
    if (!clipState.vo.file) {
      clipState.vo.vault_id = chosenVo;
    }

    // 4. R31 Vault PiP asset picker (video_clip, video, thumbnail, pack_icon)
    const pipSel = document.getElementById("clipPipVaultSelect");
    const pipAssets = sortFn(items.filter(isActivePipAsset));
    const chosenPip = populateSelect(
      pipSel,
      pipAssets,
      "Pick a Vault clip, cover, or avatar...",
      clipState.pip.vault_id || (pipSel ? pipSel.value : ""),
      true
    );
    if (!clipState.pip.file) {
      clipState.pip.vault_id = chosenPip;
    }

    // 5. R32: Soundboard SFX picker strictly filtered to active category/kind === "sfx" (never voice_over or video_clip!)
    const sfxSel = document.getElementById("clipSfxSelect");
    const sfxOnly = sortFn(items.filter(isActiveStrictSfxItem));
    populateSelect(
      sfxSel,
      sfxOnly,
      "Generate or save an SFX clip in Song Lab first...",
      sfxSel ? sfxSel.value : "",
      false
    );
  }

  function syncBgmAudioSource() {
    const aud = document.getElementById("clipBgmAudio");
    if (!aud) return;
    const id = clipState.bgmVaultId;
    if (!id) {
      try { aud.pause(); } catch (_err) {}
      aud.removeAttribute("src");
      return;
    }
    const found = App.state.vaultItems.find((v) => v.id === id);
    const url = (found && found.urls && (found.urls.mp3 || found.urls.stream)) ||
      ("/api/aux/vault/" + encodeURIComponent(id) + "/download?fmt=mp3&inline=1");
    if (aud.getAttribute("data-bgm-id") !== id) {
      aud.setAttribute("data-bgm-id", id);
      App.attachMediaFallback(aud, url);
    }
    aud.volume = clampNum(clipState.bgmVolume, 0, 1, 0.25);
  }

  function addLocalFiles(fileList) {
    const files = Array.from(fileList || []);
    if (!files.length) return;
    const maxSegs = clipState.capabilities.max_segments || CLIP_MAX_SEGMENTS;
    const maxBytes = clipState.capabilities.max_upload_bytes || CLIP_MAX_FILE_BYTES;
    let added = 0;
    let pushedUndo = false;

    files.forEach((file) => {
      if (clipState.segments.length >= maxSegs) {
        App.toast("You can stitch up to " + maxSegs + " clips in one video!", "warn");
        return;
      }
      if (!file || !Number.isFinite(file.size) || file.size <= 0) {
        App.toast("That clip file looks empty.", "error");
        return;
      }
      if (file.size > maxBytes) {
        const mib = Math.round(maxBytes / (1024 * 1024));
        App.toast("Clip is bigger than the " + mib + " MiB limit. Trim it shorter on your device first!", "error");
        return;
      }
      const mime = String(file.type || "").toLowerCase();
      if (mime && !mime.startsWith("video/") && !CLIP_ALLOWED_EXT_RE.test(file.name || "")) {
        App.toast("Please pick an MP4, MOV, or WebM video clip!", "error");
        return;
      }
      if (!pushedUndo) {
        pushUndoSnapshot("adding clip");
        pushedUndo = true;
      }
      const blobUrl = URL.createObjectURL(file);
      const seg = {
        localId: "seg_" + (nextLocalSegId++),
        label: scrubLabel(file.name || ("Clip " + (clipState.segments.length + 1)), 42),
        file,
        blobUrl,
        vault_id: "",
        upload_id: "",
        duration: 10,
        durationKnown: false,
        in_sec: 0,
        out_sec: 10,
        speed: 1,
        zoom: 1.0,
        instant_replay: false,
      };
      pushUndoSnapshot("adding Vault clip");
    clipState.segments.push(seg);
      clipState.selectedIdx = clipState.segments.length - 1;
      added += 1;
    });

    if (added > 0) {
      renderClipStudioUi({ reloadVideo: true });
      App.toast(
        added === 1 ? "Clip added! Preview it right away." : ("Added " + added + " clips!"),
        "success"
      );
    }
  }

  function addVaultClip(vaultId) {
    if (!vaultId) {
      App.toast("Pick a Vault video clip first!", "warn");
      return;
    }
    const maxSegs = clipState.capabilities.max_segments || CLIP_MAX_SEGMENTS;
    if (clipState.segments.length >= maxSegs) {
      App.toast("You can stitch up to " + maxSegs + " clips in one video!", "warn");
      return;
    }
    const item = App.state.vaultItems.find((v) => v.id === vaultId);
    if (!item || !isActiveVideoClip(item)) {
      App.toast("That Vault clip is no longer available.", "warn");
      return;
    }
    const dur = clampNum(item.duration_secs, 1, 600, 15);
    const url = (item.urls && (item.urls.mp4 || item.urls.stream)) ||
      ("/api/aux/vault/" + encodeURIComponent(item.id) + "/download?fmt=mp4&inline=1");
    const seg = {
      localId: "seg_" + (nextLocalSegId++),
      label: scrubLabel(item.title || item.id, 42),
      file: null,
      blobUrl: "",
      remoteUrl: url,
      vault_id: item.id,
      upload_id: "",
      duration: dur,
      durationKnown: Boolean(item.duration_secs),
      in_sec: 0,
      out_sec: dur,
      speed: 1,
      zoom: 1.0,
      instant_replay: false,
    };
    pushUndoSnapshot("adding Vault clip");
    clipState.segments.push(seg);
    clipState.selectedIdx = clipState.segments.length - 1;
    renderClipStudioUi({ reloadVideo: true });
    App.toast("Added Vault clip to your timeline!", "success");
  }

  function selectClip(idx) {
    if (idx < 0 || idx >= clipState.segments.length) return;
    clipState.selectedIdx = idx;
    renderClipStudioUi({ reloadVideo: true });
  }

  function moveClip(idx, delta) {
    const target = idx + delta;
    if (idx < 0 || target < 0 || idx >= clipState.segments.length || target >= clipState.segments.length) return;
    pushUndoSnapshot("reordering clips");
    const tmp = clipState.segments[idx];
    clipState.segments[idx] = clipState.segments[target];
    clipState.segments[target] = tmp;
    clipState.selectedIdx = target;
    renderClipStudioUi({ reloadVideo: false });
  }

  function formatTimecode(sec) {
    const s = Math.max(0, Number(sec) || 0);
    const m = Math.floor(s / 60);
    const rem = s - m * 60;
    return m + ":" + (rem < 10 ? "0" : "") + rem.toFixed(1);
  }

  function syncTransportBar() {
    const vid = document.getElementById("clipPreviewVideo");
    const playBtn = document.getElementById("clipPlayPauseBtn");
    const playLbl = document.getElementById("clipPlayPauseLbl");
    const tcEl = document.getElementById("clipTimecodeReadout");
    const splitBtn = document.getElementById("clipSplitBtn");
    const seg = getSelectedSegment();
    const hasSeg = Boolean(seg);
    const maxSegs = clipState.capabilities.max_segments || CLIP_MAX_SEGMENTS;
    if (playBtn) playBtn.disabled = !hasSeg;
    if (playLbl) playLbl.textContent = (vid && !vid.paused && hasSeg) ? "Pause" : "Play";
    if (tcEl) {
      if (!seg) {
        tcEl.textContent = "0:00.0 / 0:00.0";
      } else {
        const cur = vid ? clampNum(vid.currentTime, seg.in_sec || 0, seg.out_sec || seg.duration || 0, seg.in_sec || 0) : (seg.in_sec || 0);
        tcEl.textContent = formatTimecode(cur) + " / " + formatTimecode(seg.out_sec || seg.duration || 0);
      }
    }
    if (splitBtn) {
      const span = seg ? Math.max(0, (seg.out_sec || seg.duration || 0) - (seg.in_sec || 0)) : 0;
      splitBtn.disabled = !hasSeg || span < 0.6 || clipState.segments.length >= maxSegs;
    }
  }

  function splitSelectedClipAtPlayhead() {
    const idx = clipState.selectedIdx;
    if (idx < 0 || idx >= clipState.segments.length) return false;
    const maxSegs = clipState.capabilities.max_segments || CLIP_MAX_SEGMENTS;
    if (clipState.segments.length >= maxSegs) {
      App.toast("You already have " + maxSegs + " clips (max for one video)!", "warn");
      return false;
    }
    const seg = clipState.segments[idx];
    const start = Math.max(0, Number(seg.in_sec) || 0);
    const end = Math.max(start, Number(seg.out_sec || seg.duration) || 0);
    if (end - start < 0.6) {
      App.toast("Clip is too short to split right now!", "warn");
      return false;
    }
    const vid = document.getElementById("clipPreviewVideo");
    const cur = vid ? Number(vid.currentTime) : NaN;
    let splitSec = (start + end) / 2;
    if (Number.isFinite(cur) && cur > start + 0.3 && cur < end - 0.3) {
      splitSec = cur;
    }
    splitSec = round1(clampNum(splitSec, start + 0.3, end - 0.3, (start + end) / 2));

    pushUndoSnapshot("splitting clip");
    const right = cloneSegmentForSnapshot(seg);
    right.localId = "seg_" + (nextLocalSegId++);
    seg.out_sec = splitSec;
    right.in_sec = splitSec;
    right.out_sec = end;
    clipState.segments.splice(idx + 1, 0, right);
    clipState.selectedIdx = idx + 1;
    renderClipStudioUi({ reloadVideo: true });
    App.toast("Clip split! Tip: add 0.5x Slow-Mo or Zoom to just this part!", "success");
    return true;
  }

  function renderVisualTimeline() {
    const host = document.getElementById("clipVisualTimeline");
    if (!host) return;
    host.textContent = "";

    const makeLane = (lblText, cls) => {
      const row = document.createElement("div");
      row.className = "clip-vt-row";
      const lbl = document.createElement("span");
      lbl.className = "clip-vt-lbl";
      lbl.textContent = lblText;
      const track = document.createElement("div");
      track.className = "clip-vt-track " + cls;
      row.appendChild(lbl);
      row.appendChild(track);
      host.appendChild(row);
      return track;
    };

    // Track 1: Video Clips
    const vidTrack = makeLane("Video", "clip-vt-video");
    if (!clipState.segments.length) {
      const empty = document.createElement("button");
      empty.type = "button";
      empty.className = "clip-vt-pill is-empty";
      empty.textContent = "+ Add gameplay clip";
      empty.addEventListener("click", () => {
        selectToolTab("clips");
        const inp = document.getElementById("clipFileInput");
        if (inp) { inp.value = ""; inp.click(); }
      });
      vidTrack.appendChild(empty);
    } else {
      const vid = document.getElementById("clipPreviewVideo");
      const curTime = vid ? Number(vid.currentTime || 0) : 0;
      const totalDur = Math.max(1, clipState.segments.reduce((acc, s) => acc + Math.max(0.4, (s.out_sec || s.duration || 1) - (s.in_sec || 0)), 0));
      clipState.segments.forEach((seg, idx) => {
        const start = Number(seg.in_sec || 0);
        const end = Math.max(start + 0.4, Number(seg.out_sec || seg.duration || 1));
        const dur = end - start;
        const pct = Math.max(16, Math.round((dur / totalDur) * 100));
        const blk = document.createElement("button");
        blk.type = "button";
        blk.className = "clip-vt-clip" + (idx === clipState.selectedIdx ? " is-selected" : "");
        blk.style.flexGrow = String(Math.max(1, pct));
        const tagParts = ["#" + (idx + 1) + " (" + round1(dur) + "s)"];
        if (seg.speed && seg.speed !== 1) tagParts.push(seg.speed + "x");
        if (seg.instant_replay) tagParts.push("Replay");
        if (seg.zoom && seg.zoom > 1.01) tagParts.push("Zoom");
        blk.textContent = tagParts.join(" | ");
        blk.title = scrubLabel(seg.name || ("Clip " + (idx + 1)), 60);
        if (idx === clipState.selectedIdx) {
          const frac = clampNum((curTime - start) / dur, 0, 1, 0);
          const head = document.createElement("span");
          head.className = "clip-vt-playhead";
          head.style.left = (frac * 100).toFixed(1) + "%";
          blk.appendChild(head);
        }
        blk.addEventListener("click", () => {
          clipState.selectedIdx = idx;
          renderClipStudioUi({ reloadVideo: true });
        });
        vidTrack.appendChild(blk);
      });
    }

    // Track 2: Audio (Voice-Over & Music)
    const audTrack = makeLane("Audio", "clip-vt-audio");
    const hasVo = Boolean(clipState.vo.vault_id || (clipState.vo.file && clipState.vo.kept));
    const voPill = document.createElement("button");
    voPill.type = "button";
    voPill.className = "clip-vt-pill is-audio" + (hasVo ? " is-active" : "");
    voPill.textContent = hasVo ? "Voice-Over Ready" : "+ Add Voice";
    voPill.addEventListener("click", () => selectToolTab("voice"));
    audTrack.appendChild(voPill);

    const hasBgm = Boolean(clipState.bgmVaultId);
    const bgmPill = document.createElement("button");
    bgmPill.type = "button";
    bgmPill.className = "clip-vt-pill is-audio" + (hasBgm ? " is-active" : "");
    bgmPill.textContent = hasBgm ? "Music Ready" : "+ Add Music";
    bgmPill.addEventListener("click", () => selectToolTab("music"));
    audTrack.appendChild(bgmPill);

    // Track 3: FX & Text (PiP, SFX, Captions)
    const fxTrack = makeLane("FX", "clip-vt-fx");
    const hasPip = clipState.pip.mode !== "off" && Boolean(clipState.pip.vault_id || clipState.pip.file);
    const pipPill = document.createElement("button");
    pipPill.type = "button";
    pipPill.className = "clip-vt-pill is-fx" + (hasPip ? " is-active" : "");
    pipPill.textContent = hasPip ? "PiP On" : "+ Webcam PiP";
    pipPill.addEventListener("click", () => selectToolTab("pip"));
    fxTrack.appendChild(pipPill);

    const sfxPill = document.createElement("button");
    sfxPill.type = "button";
    sfxPill.className = "clip-vt-pill is-fx" + (clipState.sfxHits.length ? " is-active" : "");
    sfxPill.textContent = clipState.sfxHits.length ? (clipState.sfxHits.length + " SFX") : "+ SFX";
    sfxPill.addEventListener("click", () => selectToolTab("pip"));
    fxTrack.appendChild(sfxPill);

    const capPill = document.createElement("button");
    capPill.type = "button";
    capPill.className = "clip-vt-pill is-fx" + (clipState.captions.length ? " is-active" : "");
    capPill.textContent = clipState.captions.length ? (clipState.captions.length + " Text") : "+ Text";
    capPill.addEventListener("click", () => selectToolTab("captions"));
    fxTrack.appendChild(capPill);
  }

  function duplicateClip(idx) {
    if (idx < 0 || idx >= clipState.segments.length) return false;
    const maxSegs = clipState.capabilities.max_segments || CLIP_MAX_SEGMENTS;
    if (clipState.segments.length >= maxSegs) {
      App.toast("You can stitch up to " + maxSegs + " clips in one video!", "warn");
      return false;
    }
    pushUndoSnapshot("copying clip");
    const src = clipState.segments[idx];
    const copy = cloneSegmentForSnapshot(src);
    copy.localId = "seg_" + (nextLocalSegId++);
    clipState.segments.splice(idx + 1, 0, copy);
    clipState.selectedIdx = idx + 1;
    renderClipStudioUi({ reloadVideo: true });
    App.toast("Clip copied! Tip: turn on 0.5x Slow-Mo for an instant replay!", "success");
    return true;
  }

  function removeClip(idx) {
    if (idx < 0 || idx >= clipState.segments.length) return;
    pushUndoSnapshot("removing clip");
    const removed = clipState.segments.splice(idx, 1)[0];
    revokeSegmentBlob(removed);
    if (!clipState.segments.length) {
      clipState.selectedIdx = -1;
    } else if (clipState.selectedIdx >= clipState.segments.length) {
      clipState.selectedIdx = clipState.segments.length - 1;
    }
    renderClipStudioUi({ reloadVideo: true });
  }

  function updateToolTabLabels() {
    const hasSpeedFx = clipState.segments.some((s) => s.speed !== 1 || s.zoom > 1.01 || s.instant_replay);
    const hasVo = Boolean(clipState.vo.vault_id || (clipState.vo.file && clipState.vo.kept));
    const hasPip = clipState.pip.mode !== "off" && Boolean(clipState.pip.vault_id || clipState.pip.file);
    const pipSfxCount = (hasPip ? 1 : 0) + clipState.sfxHits.length;
    const labels = {
      clips: clipState.segments.length ? ("Clips (" + clipState.segments.length + ")") : "Clips",
      speed: hasSpeedFx ? "Speed \u2713" : "Speed",
      voice: hasVo ? "Voice \u2713" : "Voice",
      pip: pipSfxCount ? ("PiP (" + pipSfxCount + ")") : "PiP & SFX",
      captions: clipState.captions.length ? ("Text (" + clipState.captions.length + ")") : "Text",
      music: clipState.bgmVaultId ? "Music \u2713" : "Music",
      build: "Export",
    };
    document.querySelectorAll("[data-clip-tab]").forEach((btn) => {
      const id = btn.getAttribute("data-clip-tab") || "";
      if (!labels[id]) return;
      const lbl = btn.querySelector(".clip-tab-lbl");
      if (lbl) lbl.textContent = labels[id];
      else btn.textContent = labels[id];
    });
  }

  function syncTrimBarVisibility() {
    const trimBar = document.getElementById("clipTrimBar");
    if (trimBar) {
      const showTrim = clipState.segments.length > 0 && clipState.activeTool === "clips";
      trimBar.classList.toggle("hidden", !showTrim);
    }
    const hasAnyWork = isCurrentEditorNonEmpty() || clipDraftAvailable || Boolean(clipState.generatedChaptersText);
    const seqSec = document.getElementById("clipSeqSection");
    if (seqSec) {
      const showSeq = clipState.activeTool === "clips" || hasAnyWork;
      seqSec.classList.toggle("hidden", !showSeq);
    }
    const seqStrip = document.getElementById("clipSequenceStrip");
    if (seqStrip) {
      const showStrip = clipState.segments.length > 0 || clipState.activeTool === "clips";
      seqStrip.classList.toggle("hidden", !showStrip);
    }
    const seqLbl = document.getElementById("clipSeqLabel");
    if (seqLbl) {
      seqLbl.textContent = (clipState.segments.length > 0 || clipState.activeTool === "clips")
        ? "Clip Order (1 to 5 clips)"
        : "Project Controls";
    }
    const clearBtn = document.getElementById("clipClearProjectBtn");
    if (clearBtn) {
      clearBtn.disabled = clipState.busy || !hasAnyWork;
      clearBtn.textContent = (clipState.segments.length === 0 && hasAnyWork) ? "Start Fresh" : "Clear Project";
    }
  }

  function renderCueTrack() {
    const track = document.getElementById("clipCueTrack");
    if (!track) return;
    track.textContent = "";
    const chips = [];

    if (clipState.vo.vault_id || (clipState.vo.file && clipState.vo.kept)) {
      chips.push({ cls: "is-vo", text: "VO " + formatSecLabel(clipState.vo.offset_sec) + " (" + clipState.vo.preset + ")" });
    }
    clipState.sfxHits.forEach((h) => {
      chips.push({ cls: "is-sfx", text: "SFX " + formatSecLabel(h.at_sec) });
    });
    clipState.captions.forEach((c) => {
      chips.push({ cls: "is-cap", text: "Cap " + formatSecLabel(c.start_sec) + "-" + formatSecLabel(c.end_sec) });
    });

    if (!chips.length) {
      track.classList.add("hidden");
      return;
    }
    track.classList.remove("hidden");
    chips.forEach((ch) => {
      const span = document.createElement("span");
      span.className = "clip-cue-chip " + ch.cls;
      span.textContent = ch.text;
      track.appendChild(span);
    });
  }

  function renderLivePreviewOverlay() {
    const overlay = document.getElementById("clipLiveOverlay");
    if (!overlay) return;
    overlay.textContent = "";

    // 1. Live PiP Corner or 9:16 Shorts Split preview frame (strict CSP CSS classes only)
    if (clipState.pip.mode === "shorts_split") {
      const splitBox = document.createElement("div");
      splitBox.className = "clip-live-split-top";
      splitBox.textContent = "Top Cam / Avatar: " + (clipState.pip.label || "Pick Vault Asset");
      overlay.appendChild(splitBox);
    } else if (clipState.pip.mode === "corner") {
      const corner = PIP_CORNERS.indexOf(clipState.pip.corner) !== -1 ? clipState.pip.corner : "tr";
      const size = PIP_SIZES.indexOf(clipState.pip.size) !== -1 ? clipState.pip.size : "medium";
      const border = PIP_BORDERS.indexOf(clipState.pip.border) !== -1 ? clipState.pip.border : "purple";
      const pipBox = document.createElement("div");
      pipBox.className = "clip-live-pip is-corner-" + corner + " is-size-" + size + " is-border-" + border;
      pipBox.textContent = clipState.pip.label ? ("PiP: " + scrubLabel(clipState.pip.label, 18)) : "Corner PiP";
      overlay.appendChild(pipBox);
    }

    // 2. Live Pop Caption badge preview (synced to currentTime, or latest caption while editing Captions tab)
    if (clipState.captions.length > 0) {
      const vid = document.getElementById("clipPreviewVideo");
      const curT = vid && Number.isFinite(vid.currentTime) ? vid.currentTime : 0;
      let activeCap = clipState.captions.find((c) => curT >= c.start_sec && curT <= c.end_sec) || null;
      if (!activeCap && clipState.activeTool === "captions") {
        activeCap = clipState.captions[clipState.captions.length - 1];
      }
      if (activeCap) {
        const capEl = document.createElement("div");
        capEl.className = "clip-live-caption";
        capEl.textContent = activeCap.text;
        overlay.appendChild(capEl);
      }
    }

    const stage = document.getElementById("clipVideoStage");
    if (stage) {
      const hasOv = overlay.children.length > 0;
      if (hasOv && clipState.segments.length === 0) {
        const hint = document.createElement("div");
        hint.className = "clip-live-hint";
        hint.textContent = "Effects preview";
        overlay.appendChild(hint);
      }
      stage.classList.toggle("has-live-overlay", hasOv);
    }
  }

  function selectToolTab(toolId) {
    const valid = ["clips", "speed", "voice", "pip", "captions", "music", "build"];
    clipState.activeTool = valid.indexOf(toolId) !== -1 ? toolId : "clips";
    document.querySelectorAll("[data-clip-tab]").forEach((btn) => {
      const active = btn.getAttribute("data-clip-tab") === clipState.activeTool;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });
    document.querySelectorAll("[data-clip-panel]").forEach((panel) => {
      const show = panel.getAttribute("data-clip-panel") === clipState.activeTool;
      panel.classList.toggle("hidden", !show);
    });
    syncTrimBarVisibility();
    updateToolTabLabels();
    renderLivePreviewOverlay();
  }

  /* ========================
     R31: LIVE MIC VOICE-OVER RECORDER (3-2-1 GO! + Safari MP4 / Chrome WebM)
     ======================== */
  async function startVoiceOverCountdown() {
    if (clipState.vo.recording || clipState.vo.countingDown || clipState.busy) return;
    if (!navigator.mediaDevices || typeof navigator.mediaDevices.getUserMedia !== "function" || typeof window.MediaRecorder !== "function") {
      App.toast("This browser does not support mic recording here. Try Safari or Chrome over HTTPS!", "warn");
      return;
    }
    stopCamHardware(false);
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (_err) {
      App.toast("Mic permission was not allowed. You can allow mic access in your browser bar!", "warn");
      return;
    }
    activeMicStream = stream;
    clipState.vo.countingDown = true;
    renderVoiceControls();

    const cdEl = document.getElementById("clipRecCountdown");
    const steps = ["3", "2", "1", "GO!"];
    let idx = 0;

    function tick() {
      if (!clipState.vo.countingDown || !activeMicStream) return;
      if (cdEl) {
        cdEl.classList.remove("hidden");
        cdEl.textContent = steps[idx];
      }
      if (idx < steps.length - 1) {
        idx += 1;
        activeCountdownTimer = window.setTimeout(tick, 700);
      } else {
        activeCountdownTimer = window.setTimeout(() => {
          if (cdEl) {
            cdEl.textContent = "";
            cdEl.classList.add("hidden");
          }
          beginMicCapture();
        }, 400);
      }
    }
    tick();
  }

  function beginMicCapture() {
    if (!activeMicStream) return;
    clipState.vo.countingDown = false;
    const mime = negotiateMime([
      "audio/mp4",
      "audio/webm;codecs=opus",
      "audio/webm",
      "audio/ogg;codecs=opus",
    ]);
    activeMicChunks = [];
    activeMicDiscarded = false;
    let rec;
    try {
      rec = mime ? new window.MediaRecorder(activeMicStream, { mimeType: mime }) : new window.MediaRecorder(activeMicStream);
    } catch (_err) {
      stopMicHardware(false);
      App.toast("Could not start mic recorder on this device.", "error");
      renderVoiceControls();
      return;
    }
    activeMicRecorder = rec;
    clipState.vo.recording = true;

    // Sync muted/ducked preview playback during Voice-Over take
    const vid = document.getElementById("clipPreviewVideo");
    const prevMuted = vid ? vid.muted : false;
    if (vid && getSelectedSegment()) {
      vid.muted = true;
      try {
        vid.currentTime = getSelectedSegment().in_sec || 0;
        const p = vid.play();
        if (p && p.catch) p.catch(() => {});
      } catch (_err) {}
    }

    rec.ondataavailable = (ev) => {
      if (ev && ev.data && ev.data.size > 0) {
        activeMicChunks.push(ev.data);
      }
    };
    rec.onstop = () => {
      if (vid) {
        try { vid.pause(); } catch (_err) {}
        vid.muted = prevMuted;
      }
      if (activeMicDiscarded) {
        activeMicChunks = [];
        return;
      }
      const chosenMime = rec.mimeType || mime || "audio/webm";
      const ext = chosenMime.indexOf("mp4") !== -1 ? "m4a" : (chosenMime.indexOf("ogg") !== -1 ? "ogg" : "webm");
      const blob = new Blob(activeMicChunks, { type: chosenMime });
      activeMicChunks = [];
      stopMicHardware(false);
      if (blob.size <= 0) {
        renderVoiceControls();
        return;
      }
      const maxVoBytes = clipState.capabilities.max_voice_over_bytes || CLIP_MAX_VO_BYTES;
      if (blob.size > maxVoBytes) {
        App.toast("Voice-over recording is over 16 MB. Try a shorter take!", "warn");
        renderVoiceControls();
        return;
      }
      revokeUrlSafe(clipState.vo.blobUrl);
      const file = new File([blob], "voice-over-take." + ext, { type: chosenMime });
      clipState.vo.file = file;
      clipState.vo.blobUrl = URL.createObjectURL(blob);
      clipState.vo.vault_id = "";
      clipState.vo.kept = true;
      clipState.vo.label = "Live Mic Voice-Over";
      renderVoiceControls();
      renderTrimAndEffectControls();
      App.toast("Voice-over recorded! Preview it or hit Keep!", "success");
    };

    rec.start(250);
    renderVoiceControls();
  }

  function renderVoiceControls() {
    const startBtn = document.getElementById("clipVoStartBtn");
    const stopBtn = document.getElementById("clipVoStopBtn");
    const previewWrap = document.getElementById("clipVoPreviewWrap");
    const previewAud = document.getElementById("clipVoPreviewAudio");
    const statusEl = document.getElementById("clipVoStatus");
    const offsetInp = document.getElementById("clipVoOffsetInput");
    const volRange = document.getElementById("clipVoVolRange");
    const volLbl = document.getElementById("clipVoVolLabel");

    const busyRec = clipState.vo.recording || clipState.vo.countingDown;
    if (startBtn) {
      startBtn.disabled = busyRec || clipState.busy;
      startBtn.textContent = clipState.vo.countingDown
        ? "Get Ready..."
        : (clipState.vo.file ? "Re-Record Mic Take" : "Record Voice-Over (3-2-1)");
    }
    if (stopBtn) {
      stopBtn.classList.toggle("hidden", !busyRec);
      stopBtn.disabled = !busyRec;
    }
    if (previewWrap && previewAud) {
      const hasLocal = Boolean(clipState.vo.blobUrl);
      previewWrap.classList.toggle("hidden", !hasLocal);
      if (hasLocal && previewAud.getAttribute("data-vo-src") !== clipState.vo.blobUrl) {
        previewAud.setAttribute("data-vo-src", clipState.vo.blobUrl);
        previewAud.src = clipState.vo.blobUrl;
      } else if (!hasLocal) {
        previewAud.removeAttribute("src");
        previewAud.removeAttribute("data-vo-src");
      }
    }
    if (statusEl) {
      if (clipState.vo.recording) {
        statusEl.textContent = "Recording live mic! Tap Stop Recording when done.";
      } else if (clipState.vo.file && clipState.vo.kept) {
        statusEl.textContent = "Ready: Live Mic Voice-Over (FX: " + clipState.vo.preset + ").";
      } else if (clipState.vo.vault_id) {
        statusEl.textContent = "Ready: Vault Voice-Over selected (FX: " + clipState.vo.preset + ").";
      } else {
        statusEl.textContent = "Optional: Record live commentary or pick a Vault voice clip.";
      }
    }
    if (offsetInp) offsetInp.value = String(round1(clipState.vo.offset_sec));
    if (volRange) volRange.value = String(Math.round(clipState.vo.volume * 100));
    if (volLbl) volLbl.textContent = Math.round(clipState.vo.volume * 100) + "%";

    document.querySelectorAll("[data-vo-preset]").forEach((btn) => {
      const p = btn.getAttribute("data-vo-preset") || "clean";
      const active = clipState.vo.preset === p;
      btn.classList.toggle("is-selected", active);
      btn.setAttribute("aria-pressed", active ? "true" : "false");
    });
  }

  /* ========================
     R31: PIP FACECAM / WEBCAM / AVATAR + SFX HITS
     ======================== */
  async function startWebcamRecording() {
    if (clipState.pip.recording || clipState.busy) return;
    if (!navigator.mediaDevices || typeof navigator.mediaDevices.getUserMedia !== "function" || typeof window.MediaRecorder !== "function") {
      App.toast("This browser does not support webcam recording here. Pick a Vault clip or avatar instead!", "warn");
      return;
    }
    stopMicHardware(false);
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "user", width: { ideal: 640 }, height: { ideal: 480 } }, audio: false });
    } catch (_err) {
      App.toast("Camera permission was not allowed. You can still use any Vault clip or cover as PiP!", "warn");
      return;
    }
    activeCamStream = stream;
    const camLive = document.getElementById("clipCamLiveVideo");
    if (camLive) {
      camLive.srcObject = stream;
      camLive.classList.remove("hidden");
      try {
        const p = camLive.play();
        if (p && p.catch) p.catch(() => {});
      } catch (_err) {}
    }

    const mime = negotiateMime([
      "video/mp4",
      "video/webm;codecs=vp9",
      "video/webm;codecs=vp8",
      "video/webm",
    ]);
    activeCamChunks = [];
    activeCamDiscarded = false;
    let rec;
    try {
      rec = mime ? new window.MediaRecorder(stream, { mimeType: mime }) : new window.MediaRecorder(stream);
    } catch (_err) {
      stopCamHardware(false);
      App.toast("Could not start webcam recorder on this device.", "error");
      renderPipControls();
      return;
    }
    activeCamRecorder = rec;
    clipState.pip.recording = true;

    rec.ondataavailable = (ev) => {
      if (ev && ev.data && ev.data.size > 0) {
        activeCamChunks.push(ev.data);
      }
    };
    rec.onstop = () => {
      if (activeCamDiscarded) {
        activeCamChunks = [];
        return;
      }
      const chosenMime = rec.mimeType || mime || "video/webm";
      const ext = chosenMime.indexOf("mp4") !== -1 ? "mp4" : "webm";
      const blob = new Blob(activeCamChunks, { type: chosenMime });
      activeCamChunks = [];
      stopCamHardware(false);
      if (blob.size <= 0) {
        renderPipControls();
        return;
      }
      revokeUrlSafe(clipState.pip.blobUrl);
      clipState.pip.file = new File([blob], "facecam-pip." + ext, { type: chosenMime });
      clipState.pip.blobUrl = URL.createObjectURL(blob);
      clipState.pip.vault_id = "";
      clipState.pip.label = "Live Facecam Take";
      if (clipState.pip.mode === "off") clipState.pip.mode = "corner";
      renderPipControls();
      renderTrimAndEffectControls();
      App.toast("Facecam recorded! Pick a corner or 9:16 Shorts Split!", "success");
    };

    rec.start(250);
    renderPipControls();
  }

  function renderPipControls() {
    const startCam = document.getElementById("clipCamStartBtn");
    const stopCam = document.getElementById("clipCamStopBtn");
    const clearPip = document.getElementById("clipPipClearBtn");
    const pipStatus = document.getElementById("clipPipStatus");
    const cornerBox = document.getElementById("clipPipCornerOpts");

    if (startCam) startCam.disabled = clipState.pip.recording || clipState.busy;
    if (stopCam) {
      stopCam.classList.toggle("hidden", !clipState.pip.recording);
      stopCam.disabled = !clipState.pip.recording;
    }
    const hasSource = Boolean(clipState.pip.file || clipState.pip.vault_id);
    if (clearPip) clearPip.classList.toggle("hidden", !hasSource && clipState.pip.mode === "off");
    if (cornerBox) cornerBox.classList.toggle("hidden", clipState.pip.mode !== "corner");

    if (pipStatus) {
      if (clipState.pip.recording) {
        pipStatus.textContent = "Recording facecam! Tap Stop Cam when ready.";
      } else if (clipState.pip.mode === "off") {
        pipStatus.textContent = "PiP is OFF. Choose Corner PiP or 9:16 Shorts Split.";
      } else if (!hasSource) {
        pipStatus.textContent = "Pick a Vault clip/cover or record a live facecam take!";
      } else {
        pipStatus.textContent = (clipState.pip.mode === "shorts_split" ? "9:16 Top Cam / Bottom Game: " : "Corner PiP: ") +
          (clipState.pip.label || "Vault asset selected");
      }
    }

    document.querySelectorAll("[data-pip-mode]").forEach((btn) => {
      const m = btn.getAttribute("data-pip-mode") || "off";
      const active = clipState.pip.mode === m;
      btn.classList.toggle("is-selected", active);
      btn.setAttribute("aria-pressed", active ? "true" : "false");
    });
    document.querySelectorAll("[data-pip-corner]").forEach((btn) => {
      const c = btn.getAttribute("data-pip-corner") || "tr";
      const active = clipState.pip.corner === c;
      btn.classList.toggle("is-selected", active);
      btn.setAttribute("aria-pressed", active ? "true" : "false");
    });
    document.querySelectorAll("[data-pip-size]").forEach((btn) => {
      const s = btn.getAttribute("data-pip-size") || "medium";
      const active = clipState.pip.size === s;
      btn.classList.toggle("is-selected", active);
      btn.setAttribute("aria-pressed", active ? "true" : "false");
    });
    document.querySelectorAll("[data-pip-border]").forEach((btn) => {
      const b = btn.getAttribute("data-pip-border") || "purple";
      const active = clipState.pip.border === b;
      btn.classList.toggle("is-selected", active);
      btn.setAttribute("aria-pressed", active ? "true" : "false");
    });
  }

  function playBuiltinSfxPreview(presetId) {
    if (BUILTIN_SFX_IDS.indexOf(presetId) === -1) return;
    if (activeSfxAudition) {
      try { activeSfxAudition.pause(); } catch (_err) {}
      activeSfxAudition = null;
    }
    try {
      const aud = new Audio();
      aud.volume = clampNum(clipState.sfxVolume, 0.1, 1.0, 0.8);
      activeSfxAudition = aud;
      const url = "/api/aux/clips/builtin-sfx/" + encodeURIComponent(presetId);
      if (typeof App.attachMediaFallback === "function") {
        App.attachMediaFallback(aud, url);
      } else {
        aud.src = url;
      }
      const p = aud.play();
      if (p && p.catch) p.catch(() => {});
    } catch (_err) {}
  }

  function addBuiltinSfxHitAtPlayhead(presetId, labelOpt, atSecOpt) {
    if (BUILTIN_SFX_IDS.indexOf(presetId) === -1) return false;
    playBuiltinSfxPreview(presetId);
    const maxSfx = clipState.capabilities.max_sfx_hits || CLIP_MAX_SFX_HITS;
    if (clipState.sfxHits.length >= maxSfx) {
      App.toast("You can drop up to " + maxSfx + " SFX hits per video!", "warn");
      return false;
    }
    const spec = DEFAULT_BUILTIN_SFX.find((p) => p.preset_id === presetId);
    const label = scrubLabel(labelOpt || (spec && spec.label) || presetId, 36);
    const vid = document.getElementById("clipPreviewVideo");
    const atSec = atSecOpt !== undefined
      ? round1(clampNum(atSecOpt, 0, 300, 0))
      : round1(clampNum(vid && Number.isFinite(vid.currentTime) ? vid.currentTime : 0, 0, 300, 0));

    pushUndoSnapshot("adding SFX");
    clipState.sfxHits.push({
      id: "sfx_" + (nextLocalCueId++),
      preset_id: presetId,
      label,
      at_sec: atSec,
      volume: round1(clampNum(clipState.sfxVolume, 0.1, 1.2, 0.8) * 10) / 10,
    });
    renderSfxHitsList();
    renderTrimAndEffectControls();
    App.toast("Dropped " + label + " at " + formatSecLabel(atSec) + "!", "success");
    return true;
  }

  function renderBuiltinSfxPads() {
    const grid = document.getElementById("clipSfxPadGrid");
    if (!grid) return;
    grid.textContent = "";
    const serverSpecs = Array.isArray(clipState.capabilities.builtin_sfx) ? clipState.capabilities.builtin_sfx : [];
    const labelById = {};
    serverSpecs.forEach((s) => {
      if (s && BUILTIN_SFX_IDS.indexOf(s.preset_id) !== -1 && s.label) {
        labelById[s.preset_id] = scrubLabel(s.label, 28);
      }
    });

    DEFAULT_BUILTIN_SFX.forEach((pad) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "clip-sfx-pad is-tone-" + pad.tone;
      btn.setAttribute("data-builtin-sfx", pad.preset_id);
      const label = labelById[pad.preset_id] || pad.label;
      btn.textContent = label;
      btn.addEventListener("click", () => {
        btn.classList.add("is-triggered");
        window.setTimeout(() => btn.classList.remove("is-triggered"), 220);
        addBuiltinSfxHitAtPlayhead(pad.preset_id, label);
      });
      grid.appendChild(btn);
    });
  }

  function addSfxHitAtPlayhead(vaultId, atSecOpt) {
    if (!vaultId) {
      App.toast("Pick a Sound Effect from your Vault first!", "warn");
      return;
    }
    const maxSfx = clipState.capabilities.max_sfx_hits || CLIP_MAX_SFX_HITS;
    if (clipState.sfxHits.length >= maxSfx) {
      App.toast("You can drop up to " + maxSfx + " SFX hits per video!", "warn");
      return;
    }
    const item = App.state.vaultItems.find((v) => v.id === vaultId);
    if (!item || !isActiveStrictSfxItem(item)) {
      App.toast("Pick an active Sound Effect (10s or under) from your Vault.", "warn");
      return;
    }
    const vid = document.getElementById("clipPreviewVideo");
    const atSec = atSecOpt !== undefined
      ? round1(clampNum(atSecOpt, 0, 300, 0))
      : round1(clampNum(vid ? vid.currentTime : 0, 0, 300, 0));

    pushUndoSnapshot("adding SFX");
    clipState.sfxHits.push({
      id: "sfx_" + (nextLocalCueId++),
      vault_id: item.id,
      label: scrubLabel(item.title || item.id, 36),
      at_sec: atSec,
      volume: round1(clampNum(clipState.sfxVolume, 0.1, 1.2, 0.8) * 10) / 10,
    });
    renderSfxHitsList();
    renderTrimAndEffectControls();
    App.toast("Dropped SFX at " + formatSecLabel(atSec) + "!", "success");
  }

  function renderSfxHitsList() {
    const list = document.getElementById("clipSfxList");
    const volRange = document.getElementById("clipSfxVolRange");
    const volLbl = document.getElementById("clipSfxVolLabel");
    if (volRange) volRange.value = String(Math.round(clipState.sfxVolume * 100));
    if (volLbl) volLbl.textContent = Math.round(clipState.sfxVolume * 100) + "%";
    if (!list) return;
    list.textContent = "";

    if (!clipState.sfxHits.length) {
      const p = document.createElement("p");
      p.className = "helper-note";
      p.textContent = "No SFX hits dropped yet (up to 8).";
      list.appendChild(p);
      return;
    }

    clipState.sfxHits.forEach((hit, idx) => {
      const row = document.createElement("div");
      row.className = "clip-cue-row";
      const info = document.createElement("span");
      info.className = "clip-cue-label";
      info.textContent = formatSecLabel(hit.at_sec) + " | " + hit.label + " (" + Math.round(hit.volume * 100) + "%)";
      const rmBtn = document.createElement("button");
      rmBtn.type = "button";
      rmBtn.className = "clip-seq-mini is-remove";
      rmBtn.textContent = "x";
      rmBtn.setAttribute("aria-label", "Remove SFX hit " + (idx + 1));
      rmBtn.addEventListener("click", () => {
        pushUndoSnapshot("removing SFX");
        clipState.sfxHits.splice(idx, 1);
        renderSfxHitsList();
        renderTrimAndEffectControls();
      });
      row.appendChild(info);
      row.appendChild(rmBtn);
      list.appendChild(row);
    });
  }

  /* ========================
     R31: CANVAS-2D RGBA POP CAPTIONS (<=6 captions, <=512 KiB PNG overlay)
     ======================== */
  function addPopCaption(rawText, startOpt, endOpt) {
    const text = scrubLabel(rawText, 42);
    if (!text) {
      App.toast("Type a short Pop Caption or tap a preset badge!", "warn");
      return false;
    }
    if (clipState.captions.length >= CLIP_MAX_CAPTIONS) {
      App.toast("You can add up to " + CLIP_MAX_CAPTIONS + " Pop Captions per video!", "warn");
      return false;
    }
    const vid = document.getElementById("clipPreviewVideo");
    const curT = vid && Number.isFinite(vid.currentTime) ? vid.currentTime : 0;
    const startSec = round1(clampNum(startOpt !== undefined ? startOpt : curT, 0, 299.5, 0));
    const endSec = round1(clampNum(endOpt !== undefined ? endOpt : (startSec + 2.5), startSec + 0.5, 300, startSec + 2.5));

    pushUndoSnapshot("adding Pop Caption");
    clipState.captions.push({
      id: "cap_" + (nextLocalCueId++),
      text,
      start_sec: startSec,
      end_sec: endSec,
    });
    renderCaptionsList();
    renderTrimAndEffectControls();
    updateToolTabLabels();
    renderCueTrack();
    renderLivePreviewOverlay();
    return true;
  }

  function renderCaptionsList() {
    const list = document.getElementById("clipCaptionsList");
    if (!list) return;
    list.textContent = "";

    if (!clipState.captions.length) {
      const p = document.createElement("p");
      p.className = "helper-note";
      p.textContent = "No Pop Captions added yet (up to 6 badges).";
      list.appendChild(p);
      return;
    }

    clipState.captions.forEach((cap, idx) => {
      const row = document.createElement("div");
      row.className = "clip-cue-row";
      const info = document.createElement("span");
      info.className = "clip-cue-label";
      info.textContent = formatSecLabel(cap.start_sec) + " - " + formatSecLabel(cap.end_sec) + " | " + cap.text;
      const rmBtn = document.createElement("button");
      rmBtn.type = "button";
      rmBtn.className = "clip-seq-mini is-remove";
      rmBtn.textContent = "x";
      rmBtn.setAttribute("aria-label", "Remove Pop Caption " + (idx + 1));
      rmBtn.addEventListener("click", () => {
        pushUndoSnapshot("removing Pop Caption");
        clipState.captions.splice(idx, 1);
        renderCaptionsList();
        renderTrimAndEffectControls();
        updateToolTabLabels();
        renderCueTrack();
        renderLivePreviewOverlay();
      });
      row.appendChild(info);
      row.appendChild(rmBtn);
      list.appendChild(row);
    });
  }

  function drawRoundedRectPath(ctx, x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.lineTo(x + w - r, y);
    ctx.quadraticCurveTo(x + w, y, x + w, y + r);
    ctx.lineTo(x + w, y + h - r);
    ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
    ctx.lineTo(x + r, y + h);
    ctx.quadraticCurveTo(x, y + h, x, y + h - r);
    ctx.lineTo(x, y + r);
    ctx.quadraticCurveTo(x, y, x + r, y);
    ctx.closePath();
  }

  function renderCaptionRgbaPngBase64(text, aspect) {
    const isShort = aspect === "9:16";
    const w = isShort ? 720 : 1280;
    const h = isShort ? 1280 : 720;
    const canvas = document.createElement("canvas");
    canvas.width = w;
    canvas.height = h;
    const ctx = canvas.getContext("2d");
    if (!ctx) return "";

    ctx.clearRect(0, 0, w, h);
    const clean = scrubLabel(text, 42) || "EPIC MOMENT!";
    const fontSize = isShort ? 44 : 54;
    ctx.font = "800 " + fontSize + "px 'Space Grotesk', 'Outfit', system-ui, sans-serif";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";

    const maxTextW = w - 120;
    const metrics = ctx.measureText(clean);
    const pillW = Math.min(w - 64, Math.max(240, Math.ceil(metrics.width) + 72));
    const pillH = isShort ? 96 : 108;
    const pillX = Math.round((w - pillW) / 2);
    const pillY = isShort ? Math.round(h * 0.74) : Math.round(h * 0.78);

    // Astra V1 bold voxel pill (high contrast, compact PNG compression)
    ctx.fillStyle = "rgba(16, 12, 32, 0.92)";
    drawRoundedRectPath(ctx, pillX, pillY, pillW, pillH, 24);
    ctx.fill();

    ctx.lineWidth = 6;
    ctx.strokeStyle = "#73E7D3";
    drawRoundedRectPath(ctx, pillX, pillY, pillW, pillH, 24);
    ctx.stroke();

    ctx.lineWidth = 8;
    ctx.strokeStyle = "#100C20";
    ctx.strokeText(clean, Math.round(w / 2), Math.round(pillY + pillH / 2), maxTextW);

    ctx.fillStyle = "#FFD39A";
    ctx.fillText(clean, Math.round(w / 2), Math.round(pillY + pillH / 2), maxTextW);

    const dataUrl = canvas.toDataURL("image/png");
    const comma = dataUrl.indexOf(",");
    const b64 = comma !== -1 ? dataUrl.slice(comma + 1) : dataUrl;
    const approxBytes = Math.floor((b64.length * 3) / 4);
    if (approxBytes > CLIP_MAX_CAPTION_PNG_BYTES) {
      return "";
    }
    return b64;
  }

  /* ========================
     R31: OPTIONAL READ-ONLY ASK AUX COACH (NEVER AUTO-MUTATES TIMELINE!)
     ======================== */
  async function askAuxCoach() {
    if (clipState.coachBusy) return;
    const notesInp = document.getElementById("clipCoachNotes");
    const titleInp = document.getElementById("clipTitleInput");
    const coachBtn = document.getElementById("clipCoachBtn");

    clipState.coachBusy = true;
    if (coachBtn) {
      coachBtn.disabled = true;
      coachBtn.textContent = "Thinking...";
    }

    const body = {
      title: scrubLabel((titleInp ? titleInp.value : clipState.title) || "My Gameplay Video", 100),
      duration_secs: round1(Math.max(1, estimateOutputSeconds() || 15)),
      aspect: clipState.aspect === "9:16" ? "9:16" : "16:9",
      segment_count: Math.max(1, clipState.segments.length),
      notes: scrubLabel(notesInp ? notesInp.value : "", 400),
    };

    const res = await App.api("/api/aux/clips/coach", {
      method: "POST",
      body,
    });

    clipState.coachBusy = false;
    if (coachBtn) {
      coachBtn.disabled = false;
      coachBtn.textContent = "Ask AUX Coach";
    }

    if (res.ok && res.data) {
      clipState.coachAdvice = res.data;
      renderCoachAdvice(res.data);
      App.toast("AUX Coach shared fresh ideas! Tap any button to use one.", "success");
    } else {
      const msg = (res.data && (res.data.message || res.data.error)) || "AUX Coach is resting right now. Try again in a moment!";
      App.toast(msg, "warn");
    }
  }

  function renderCoachAdvice(data) {
    const box = document.getElementById("clipCoachOutput");
    if (!box) return;
    box.textContent = "";
    if (!data) {
      box.classList.add("hidden");
      return;
    }
    box.classList.remove("hidden");

    const hdr = document.createElement("div");
    hdr.className = "card-head-row";
    const lbl = document.createElement("span");
    lbl.className = "plan-label";
    lbl.textContent = "AUX Coach Ideas (Tap to apply)";
    const tag = document.createElement("span");
    tag.className = "status-pill status-purple";
    tag.textContent = "Read-Only Tips";
    hdr.appendChild(lbl);
    hdr.appendChild(tag);
    box.appendChild(hdr);

    if (data.hook_idea) {
      const p = document.createElement("p");
      p.className = "muted-copy";
      p.textContent = "Hook Idea: " + scrubLabel(data.hook_idea, 180);
      box.appendChild(p);
    }

    const row = document.createElement("div");
    row.className = "vault-actions-row";

    if (data.replay_sec !== null && data.replay_sec !== undefined && Number.isFinite(Number(data.replay_sec))) {
      const t = round1(clampNum(data.replay_sec, 0, 300, 0));
      const jumpBtn = document.createElement("button");
      jumpBtn.type = "button";
      jumpBtn.className = "btn btn-ghost btn-sm";
      jumpBtn.setAttribute("data-coach-jump", String(t));
      jumpBtn.textContent = "Jump to Replay (" + formatSecLabel(t) + ")";
      jumpBtn.addEventListener("click", () => {
        const vid = document.getElementById("clipPreviewVideo");
        if (vid && Number.isFinite(vid.duration)) {
          vid.currentTime = Math.min(vid.duration, t);
        }
        App.toast("Jumped preview to " + formatSecLabel(t) + "!", "info");
      });
      row.appendChild(jumpBtn);
    }

    if (data.sfx_cue) {
      const sfxNote = document.createElement("span");
      sfxNote.className = "helper-note";
      sfxNote.textContent = "SFX Tip: " + scrubLabel(data.sfx_cue, 120);
      box.appendChild(sfxNote);
    }

    if (data.voice_preset && VO_PRESETS.indexOf(String(data.voice_preset)) !== -1) {
      const vp = String(data.voice_preset);
      const vpBtn = document.createElement("button");
      vpBtn.type = "button";
      vpBtn.className = "btn btn-ghost btn-sm";
      vpBtn.setAttribute("data-coach-voice-preset", vp);
      vpBtn.textContent = "Use Voice FX: " + vp;
      vpBtn.addEventListener("click", () => {
        clipState.vo.preset = vp;
        renderVoiceControls();
        App.toast("Set Voice FX preset to " + vp + "!", "success");
      });
      row.appendChild(vpBtn);
    }

    const ideas = Array.isArray(data.caption_ideas) ? data.caption_ideas.slice(0, 4) : [];
    ideas.forEach((rawCap) => {
      const cleanCap = scrubLabel(rawCap, 42);
      if (!cleanCap) return;
      const capBtn = document.createElement("button");
      capBtn.type = "button";
      capBtn.className = "btn btn-teal btn-sm";
      capBtn.setAttribute("data-coach-caption", cleanCap);
      capBtn.textContent = "Apply Caption: " + cleanCap;
      capBtn.addEventListener("click", () => {
        if (addPopCaption(cleanCap)) {
          App.toast("Added Pop Caption: " + cleanCap, "success");
        }
      });
      row.appendChild(capBtn);
    });

    if (row.children.length) {
      box.appendChild(row);
    }
  }

  function syncPreviewVideoElement(reloadSrc) {
    const vid = document.getElementById("clipPreviewVideo");
    const emptyStage = document.getElementById("clipEmptyStage");
    const stageBox = document.getElementById("clipVideoStage");
    if (stageBox) {
      stageBox.classList.toggle("is-short-9x16", clipState.aspect === "9:16");
    }

    const seg = getSelectedSegment();
    if (!seg) {
      pausePreviewMedia();
      if (vid) {
        vid.classList.add("hidden");
        vid.removeAttribute("src");
        vid.classList.remove("is-zoom-punch");
      }
      if (emptyStage) emptyStage.classList.remove("hidden");
      return;
    }

    if (emptyStage) emptyStage.classList.add("hidden");
    if (vid) {
      vid.classList.remove("hidden");
      vid.classList.toggle("is-zoom-punch", seg.zoom > 1.01);
      vid.playbackRate = clampNum(seg.speed, 0.5, 4, 1);
      if (reloadSrc) {
        pausePreviewMedia();
        const src = seg.blobUrl || seg.remoteUrl || "";
        if (src) {
          if (seg.blobUrl) {
            vid.src = seg.blobUrl;
          } else {
            App.attachMediaFallback(vid, src);
          }
          vid.setAttribute("data-seg-id", seg.localId);
        }
      }
    }
  }

  function renderSequenceStrip() {
    const strip = document.getElementById("clipSequenceStrip");
    const countPill = document.getElementById("clipCountPill");
    if (countPill) {
      const n = clipState.segments.length;
      countPill.textContent = n + " / " + (clipState.capabilities.max_segments || CLIP_MAX_SEGMENTS) + " clips";
    }
    if (!strip) return;
    strip.textContent = "";

    if (!clipState.segments.length) {
      const p = document.createElement("p");
      p.className = "helper-note";
      p.textContent = "Add 1 to 5 gameplay clips to start editing!";
      strip.appendChild(p);
      return;
    }

    clipState.segments.forEach((seg, idx) => {
      const pill = document.createElement("div");
      pill.className = "clip-seq-pill" + (idx === clipState.selectedIdx ? " is-selected" : "");
      pill.setAttribute("data-clip-idx", String(idx));

      const mainBtn = document.createElement("button");
      mainBtn.type = "button";
      mainBtn.className = "clip-seq-main";
      mainBtn.setAttribute("aria-pressed", idx === clipState.selectedIdx ? "true" : "false");
      const durSpan = round1(Math.max(0.2, seg.out_sec - seg.in_sec));
      const tags = [];
      if (seg.speed !== 1) tags.push(seg.speed + "x");
      if (seg.instant_replay) tags.push("Replay");
      if (seg.zoom > 1.01) tags.push("Zoom");
      mainBtn.textContent = (idx + 1) + ". " + seg.label + " (" + durSpan + "s" + (tags.length ? (" | " + tags.join(", ")) : "") + ")";
      mainBtn.addEventListener("click", () => selectClip(idx));
      pill.appendChild(mainBtn);

      const maxSegs = clipState.capabilities.max_segments || CLIP_MAX_SEGMENTS;
      if (clipState.segments.length > 1) {
        const upBtn = document.createElement("button");
        upBtn.type = "button";
        upBtn.className = "clip-seq-mini";
        upBtn.setAttribute("data-clip-up", String(idx));
        upBtn.textContent = "Up";
        upBtn.disabled = idx === 0 || clipState.busy;
        upBtn.setAttribute("aria-label", "Move clip " + (idx + 1) + " earlier");
        upBtn.addEventListener("click", () => moveClip(idx, -1));
        pill.appendChild(upBtn);

        const downBtn = document.createElement("button");
        downBtn.type = "button";
        downBtn.className = "clip-seq-mini";
        downBtn.setAttribute("data-clip-down", String(idx));
        downBtn.textContent = "Down";
        downBtn.disabled = idx === clipState.segments.length - 1 || clipState.busy;
        downBtn.setAttribute("aria-label", "Move clip " + (idx + 1) + " later");
        downBtn.addEventListener("click", () => moveClip(idx, 1));
        pill.appendChild(downBtn);
      }

      const copyBtn = document.createElement("button");
      copyBtn.type = "button";
      copyBtn.className = "clip-seq-mini is-copy";
      copyBtn.setAttribute("data-clip-copy", String(idx));
      copyBtn.textContent = "Copy";
      copyBtn.disabled = clipState.segments.length >= maxSegs || clipState.busy;
      copyBtn.setAttribute("aria-label", "Duplicate clip " + (idx + 1));
      copyBtn.addEventListener("click", () => duplicateClip(idx));
      pill.appendChild(copyBtn);

      const rmBtn = document.createElement("button");
      rmBtn.type = "button";
      rmBtn.className = "clip-seq-mini is-remove";
      rmBtn.setAttribute("data-clip-remove", String(idx));
      rmBtn.textContent = "x";
      rmBtn.disabled = clipState.busy;
      rmBtn.setAttribute("aria-label", "Remove clip " + (idx + 1));
      rmBtn.addEventListener("click", () => removeClip(idx));
      pill.appendChild(rmBtn);

      strip.appendChild(pill);
    });
    syncUndoButton();
  }

  function renderTrimAndEffectControls() {
    const seg = getSelectedSegment();
    const inRange = document.getElementById("clipInRange");
    const outRange = document.getElementById("clipOutRange");
    const readout = document.getElementById("clipTrimReadout");
    const setInBtn = document.getElementById("clipSetStartBtn");
    const setOutBtn = document.getElementById("clipSetEndBtn");
    const replayToggle = document.getElementById("clipReplayToggle");
    const zoomToggle = document.getElementById("clipZoomToggle");
    const buildBtn = document.getElementById("clipBuildBtn");
    const buildSummary = document.getElementById("clipBuildSummary");

    const disabled = !seg || clipState.busy;
    if (inRange) {
      inRange.disabled = disabled;
      inRange.min = "0";
      inRange.max = String(seg ? round1(Math.max(1, seg.duration)) : 10);
      inRange.value = String(seg ? round1(seg.in_sec) : 0);
    }
    if (outRange) {
      outRange.disabled = disabled;
      outRange.min = "0.2";
      outRange.max = String(seg ? round1(Math.max(1, seg.duration)) : 10);
      outRange.value = String(seg ? round1(seg.out_sec) : 10);
    }
    if (setInBtn) setInBtn.disabled = disabled;
    if (setOutBtn) setOutBtn.disabled = disabled;

    if (readout) {
      if (!seg) {
        readout.textContent = "Pick a clip to trim Start and End.";
      } else {
        const span = round1(Math.max(0.2, seg.out_sec - seg.in_sec));
        readout.textContent = "Start " + formatSecLabel(seg.in_sec) + " to End " + formatSecLabel(seg.out_sec) + " (" + span + "s)";
      }
    }

    document.querySelectorAll("[data-clip-speed]").forEach((btn) => {
      const sp = Number(btn.getAttribute("data-clip-speed") || 1);
      btn.disabled = disabled;
      const active = Boolean(seg && seg.speed === sp);
      btn.classList.toggle("is-selected", active);
      btn.setAttribute("aria-pressed", active ? "true" : "false");
    });

    if (replayToggle) {
      replayToggle.disabled = disabled;
      const on = Boolean(seg && seg.instant_replay);
      replayToggle.classList.toggle("is-selected", on);
      replayToggle.setAttribute("aria-pressed", on ? "true" : "false");
      replayToggle.textContent = on ? "Instant Slow-Mo Replay (0.5x): ON" : "Instant Slow-Mo Replay (0.5x): OFF";
    }

    if (zoomToggle) {
      zoomToggle.disabled = disabled;
      const on = Boolean(seg && seg.zoom > 1.01);
      zoomToggle.classList.toggle("is-selected", on);
      zoomToggle.setAttribute("aria-pressed", on ? "true" : "false");
      zoomToggle.textContent = on ? "1.35x Zoom Punch: ON" : "1.35x Zoom Punch: OFF";
    }

    document.querySelectorAll("[data-clip-aspect]").forEach((btn) => {
      const asp = btn.getAttribute("data-clip-aspect") || "16:9";
      const active = clipState.aspect === asp;
      btn.classList.toggle("is-selected", active);
      btn.setAttribute("aria-pressed", active ? "true" : "false");
    });

    document.querySelectorAll("[data-clip-transition]").forEach((btn) => {
      const tr = btn.getAttribute("data-clip-transition") || "cut";
      const active = clipState.transition === tr;
      btn.classList.toggle("is-selected", active);
      btn.setAttribute("aria-pressed", active ? "true" : "false");
    });

    const duckBtn = document.getElementById("clipDuckToggle");
    if (duckBtn) {
      duckBtn.classList.toggle("is-selected", clipState.voiceDucking);
      duckBtn.setAttribute("aria-pressed", clipState.voiceDucking ? "true" : "false");
      duckBtn.textContent = clipState.voiceDucking
        ? "Voice-Priority Auto-Ducking: ON"
        : "Voice-Priority Auto-Ducking: OFF";
    }

    const volRange = document.getElementById("clipBgmVolume");
    const volLabel = document.getElementById("clipBgmVolLabel");
    if (volRange) volRange.value = String(Math.round(clipState.bgmVolume * 100));
    if (volLabel) volLabel.textContent = Math.round(clipState.bgmVolume * 100) + "%";

    if (buildBtn) {
      buildBtn.disabled = clipState.busy || clipState.segments.length === 0;
      buildBtn.textContent = clipState.busy ? "Building Video..." : "Build My Video (.mp4)";
    }

    if (buildSummary) {
      if (!clipState.segments.length) {
        buildSummary.textContent = "Add at least 1 clip in Clips & Trim first.";
      } else {
        const est = estimateOutputSeconds();
        const parts = [
          clipState.segments.length + (clipState.segments.length === 1 ? " clip" : " clips"),
          "~" + round1(est) + "s total",
          clipState.aspect === "9:16" ? "9:16 Short" : "16:9 YouTube",
          clipState.transition === "fade" ? "Smooth Fade" : "Clean Cut",
        ];
        if (clipState.bgmVaultId) parts.push("Vault Music");
        if (clipState.vo.vault_id || (clipState.vo.file && clipState.vo.kept)) parts.push("Voice-Over");
        if (clipState.pip.mode !== "off" && (clipState.pip.vault_id || clipState.pip.file)) parts.push("PiP");
        if (clipState.sfxHits.length) parts.push(clipState.sfxHits.length + " SFX");
        if (clipState.captions.length) parts.push(clipState.captions.length + " Captions");
        buildSummary.textContent = parts.join(" | ");
      }
    }

    syncTrimBarVisibility();
    updateToolTabLabels();
    renderCueTrack();
    renderLivePreviewOverlay();
    if (isCurrentEditorNonEmpty()) {
      scheduleDraftSave();
      const bar = document.getElementById("clipDraftResumeBar");
      if (bar) bar.classList.add("hidden");
    }
  }

  function estimateOutputSeconds() {
    let total = 0;
    clipState.segments.forEach((seg) => {
      const raw = Math.max(0.2, (seg.out_sec || seg.duration || 1) - (seg.in_sec || 0));
      const baseDur = raw / clampNum(seg.speed, 0.5, 4, 1);
      total += baseDur;
      if (seg.instant_replay) {
        total += raw / 0.5;
      }
    });
    return total;
  }

  function renderClipStudioUi(opts) {
    const o = opts || {};
    renderRecipeStrip();
    renderSequenceStrip();
    renderTrimAndEffectControls();
    renderVoiceControls();
    renderPipControls();
    renderBuiltinSfxPads();
    renderSfxHitsList();
    renderCaptionsList();
    syncPreviewVideoElement(Boolean(o.reloadVideo));
    selectToolTab(clipState.activeTool);
    updateToolTabLabels();
    syncTransportBar();
    renderVisualTimeline();
    renderCueTrack();
    renderLivePreviewOverlay();
  }

  function buildRenderPayload(opts) {
    const o = opts || {};
    const titleInp = document.getElementById("clipTitleInput");
    const rawTitle = (titleInp ? titleInp.value : clipState.title) || "";
    const title = scrubLabel(rawTitle, 100) || "My Gameplay Edit";
    const aspect = clipState.aspect === "9:16" ? "9:16" : "16:9";
    const segments = clipState.segments.map((seg) => ({
      vault_id: String(seg.vault_id || ""),
      in_sec: round1(Math.max(0, seg.in_sec || 0)),
      out_sec: round1(Math.max(0.2, seg.out_sec || seg.duration || 1)),
      speed: CLIP_ALLOWED_SPEEDS.indexOf(seg.speed) !== -1 ? seg.speed : 1,
      zoom: seg.zoom > 1.01 ? 1.35 : 1.0,
      instant_replay: Boolean(seg.instant_replay),
    }));
    const payload = {
      title,
      aspect,
      transition: clipState.transition === "fade" ? "fade" : "cut",
      bgm_volume: round1(clampNum(clipState.bgmVolume, 0, 1, 0.25) * 10) / 10,
      voice_ducking: Boolean(clipState.voiceDucking),
      segments,
    };
    if (clipState.bgmVaultId) {
      payload.bgm_vault_id = clipState.bgmVaultId;
    }

    // R31: Optional Voice-Over with closed preset allowlist
    if (clipState.vo.vault_id) {
      payload.voice_over = {
        vault_id: String(clipState.vo.vault_id),
        offset_sec: round1(clampNum(clipState.vo.offset_sec, 0, 300, 0)),
        preset: VO_PRESETS.indexOf(clipState.vo.preset) !== -1 ? clipState.vo.preset : "clean",
        volume: round1(clampNum(clipState.vo.volume, 0.2, 1.5, 1.0) * 10) / 10,
      };
    }

    // R31: Optional PiP (corner or 9:16 shorts_split)
    if (clipState.pip.mode !== "off" && clipState.pip.vault_id) {
      const pipMode = clipState.pip.mode === "shorts_split" && aspect === "9:16" ? "shorts_split" : "corner";
      payload.pip = {
        vault_id: String(clipState.pip.vault_id),
        mode: pipMode,
        corner: PIP_CORNERS.indexOf(clipState.pip.corner) !== -1 ? clipState.pip.corner : "tr",
        size: PIP_SIZES.indexOf(clipState.pip.size) !== -1 ? clipState.pip.size : "medium",
        border: PIP_BORDERS.indexOf(clipState.pip.border) !== -1 ? clipState.pip.border : "purple",
      };
    }

    // R31 + R34: Optional Timestamped SFX Hits (<= 8, built-in preset_id OR Vault vault_id)
    if (clipState.sfxHits.length > 0) {
      const mappedHits = [];
      clipState.sfxHits.slice(0, CLIP_MAX_SFX_HITS).forEach((hit) => {
        const atSec = round1(clampNum(hit.at_sec, 0, 300, 0));
        const vol = round1(clampNum(hit.volume, 0.1, 1.2, 0.8) * 10) / 10;
        if (hit.preset_id && BUILTIN_SFX_IDS.indexOf(hit.preset_id) !== -1) {
          mappedHits.push({ preset_id: String(hit.preset_id), at_sec: atSec, volume: vol });
        } else if (hit.vault_id) {
          mappedHits.push({ vault_id: String(hit.vault_id), at_sec: atSec, volume: vol });
        }
      });
      if (mappedHits.length > 0) {
        payload.sfx_hits = mappedHits;
      }
    }

    // R31: Optional Canvas-2D RGBA Pop Captions (<= 6, <= 512 KiB PNG each)
    if (clipState.captions.length > 0 && o.includeCaptionPngs !== false) {
      const renderedCaps = [];
      clipState.captions.slice(0, CLIP_MAX_CAPTIONS).forEach((cap) => {
        const b64 = renderCaptionRgbaPngBase64(cap.text, aspect);
        if (b64) {
          renderedCaps.push({
            png_b64: b64,
            start_sec: round1(clampNum(cap.start_sec, 0, 299.5, 0)),
            end_sec: round1(clampNum(cap.end_sec, cap.start_sec + 0.5, 300, cap.start_sec + 2.5)),
          });
        }
      });
      if (renderedCaps.length > 0) {
        payload.captions = renderedCaps;
      }
    }

    return payload;
  }

  async function sleepMs(ms) {
    return new Promise((resolve) => window.setTimeout(resolve, ms));
  }

  async function putChunkBinary(uploadId, index, blobSlice) {
    const headers = {
      "Content-Type": "application/octet-stream",
      Accept: "application/json",
    };
    if (App.state.sessionId) headers["X-Aux-Session"] = App.state.sessionId;
    if (App.state.csrfToken) headers["X-CSRF-Token"] = App.state.csrfToken;

    const resp = await fetch(
      "/api/aux/clips/upload/" + encodeURIComponent(uploadId) + "/chunk?index=" + encodeURIComponent(index),
      {
        method: "PUT",
        credentials: "same-origin",
        headers,
        body: blobSlice,
      }
    );
    let data = null;
    try {
      data = await resp.json();
    } catch (_err) {
      data = null;
    }
    return { ok: resp.ok, status: resp.status, data };
  }

  async function uploadLocalClipResumable(seg, onProgress, mediaKindOpt) {
    if (!seg || seg.vault_id) return seg ? seg.vault_id : "";
    const file = seg.file;
    if (!file) throw new Error("Missing file to upload.");
    const mediaKind = mediaKindOpt === "voice_over" ? "voice_over" : "video_clip";

    let uploadId = seg.upload_id || "";
    let chunkBytes = clipState.capabilities.chunk_bytes || CLIP_DEFAULT_CHUNK_BYTES;
    let receivedSet = new Set();

    if (uploadId) {
      const checkRes = await App.api("/api/aux/clips/upload/" + encodeURIComponent(uploadId));
      if (checkRes.ok && checkRes.data && Array.isArray(checkRes.data.received_chunks)) {
        chunkBytes = Number(checkRes.data.chunk_bytes || chunkBytes);
        checkRes.data.received_chunks.forEach((n) => receivedSet.add(Number(n)));
      } else {
        uploadId = "";
      }
    }

    if (!uploadId) {
      const initBody = {
        filename: scrubLabel(file.name || (mediaKind === "voice_over" ? "voice-over.webm" : "clip.mp4"), 80),
        title: scrubLabel(seg.label || file.name || "Clip", 80),
        total_bytes: file.size,
        mime: String(file.type || (mediaKind === "voice_over" ? "audio/webm" : "video/mp4")),
        media_kind: mediaKind,
      };
      const initRes = await App.api("/api/aux/clips/upload/init", {
        method: "POST",
        body: initBody,
      });
      if (!initRes.ok || !initRes.data || !initRes.data.upload_id) {
        throw new Error((initRes.data && (initRes.data.message || initRes.data.error)) || "Could not start upload.");
      }
      uploadId = String(initRes.data.upload_id);
      chunkBytes = Number(initRes.data.chunk_bytes || chunkBytes);
      seg.upload_id = uploadId;
    }

    clipState.activeUploadId = uploadId;
    const totalChunks = Math.max(1, Math.ceil(file.size / chunkBytes));

    for (let idx = 0; idx < totalChunks; idx += 1) {
      if (clipState.abortRequested) {
        await App.api("/api/aux/clips/upload/" + encodeURIComponent(uploadId), { method: "DELETE" });
        seg.upload_id = "";
        clipState.activeUploadId = "";
        throw new Error("Upload canceled.");
      }
      if (receivedSet.has(idx)) {
        if (onProgress) onProgress(Math.round(((idx + 1) / totalChunks) * 100));
        continue;
      }

      const start = idx * chunkBytes;
      const end = Math.min(file.size, start + chunkBytes);
      const slice = file.slice(start, end);

      let uploaded = false;
      let lastErr = "Network error uploading chunk.";
      for (let attempt = 0; attempt < 3; attempt += 1) {
        if (attempt > 0) {
          await sleepMs(400 * Math.pow(2, attempt - 1));
          const resumeRes = await App.api("/api/aux/clips/upload/" + encodeURIComponent(uploadId));
          if (resumeRes.ok && resumeRes.data && Array.isArray(resumeRes.data.received_chunks)) {
            resumeRes.data.received_chunks.forEach((n) => receivedSet.add(Number(n)));
            if (receivedSet.has(idx)) {
              uploaded = true;
              break;
            }
          }
        }
        try {
          const putRes = await putChunkBinary(uploadId, idx, slice);
          if (putRes.ok) {
            receivedSet.add(idx);
            uploaded = true;
            break;
          }
          if (putRes.status === 409) {
            const syncRes = await App.api("/api/aux/clips/upload/" + encodeURIComponent(uploadId));
            if (syncRes.ok && syncRes.data && Array.isArray(syncRes.data.received_chunks) && syncRes.data.received_chunks.indexOf(idx) !== -1) {
              receivedSet.add(idx);
              uploaded = true;
              break;
            }
          }
          lastErr = (putRes.data && (putRes.data.message || putRes.data.error)) || ("Upload chunk failed (" + putRes.status + ").");
          if (putRes.status >= 400 && putRes.status < 500 && putRes.status !== 408 && putRes.status !== 429) {
            break;
          }
        } catch (_netErr) {
          lastErr = "Wi-Fi hiccup while uploading chunk " + (idx + 1) + "/" + totalChunks + ".";
        }
      }

      if (!uploaded) {
        throw new Error(lastErr);
      }
      if (onProgress) onProgress(Math.round(((idx + 1) / totalChunks) * 100));
    }

    const doneRes = await App.api("/api/aux/clips/upload/" + encodeURIComponent(uploadId) + "/complete", {
      method: "POST",
      body: { title: seg.label || "Clip" },
    });
    clipState.activeUploadId = "";
    if (!doneRes.ok || !doneRes.data) {
      throw new Error((doneRes.data && (doneRes.data.message || doneRes.data.error)) || "Could not finish upload.");
    }
    const vaultId = String(
      (doneRes.data.item && doneRes.data.item.id) ||
      doneRes.data.vault_id ||
      ""
    );
    if (!vaultId) {
      throw new Error("Upload finished, but Vault ID was missing.");
    }
    seg.vault_id = vaultId;
    seg.upload_id = "";
    return vaultId;
  }

  function renderBuildResult(item) {
    const box = document.getElementById("clipBuildResult");
    if (!box) return;
    box.textContent = "";
    if (!item || !item.id) {
      box.classList.add("hidden");
      return;
    }
    box.classList.remove("hidden");

    const head = document.createElement("div");
    head.className = "card-head-row";
    const title = document.createElement("strong");
    title.className = "vault-title";
    title.textContent = item.title || "Your Edited Video!";
    const pill = document.createElement("span");
    pill.className = "status-pill status-teal";
    pill.textContent = "Saved to Vault!";
    head.appendChild(title);
    head.appendChild(pill);
    box.appendChild(head);

    const vid = document.createElement("video");
    vid.className = "clip-result-video";
    vid.controls = true;
    vid.playsInline = true;
    const dlUrl = (item.urls && (item.urls.mp4 || item.urls.stream)) ||
      ("/api/aux/vault/" + encodeURIComponent(item.id) + "/download?fmt=mp4&inline=1");
    App.attachMediaFallback(vid, dlUrl);
    box.appendChild(vid);

    const actions = document.createElement("div");
    actions.className = "vault-actions-row";
    const dlBtn = document.createElement("button");
    dlBtn.type = "button";
    dlBtn.className = "btn btn-teal btn-sm";
    dlBtn.textContent = "Download MP4";
    dlBtn.addEventListener("click", () => {
      const saveUrl = (item.urls && item.urls.mp4) ||
        ("/api/aux/vault/" + encodeURIComponent(item.id) + "/download?fmt=mp4");
      App.triggerDownload(saveUrl, (item.title || "my-clip-edit") + ".mp4");
    });

    const chapBtn = document.createElement("button");
    chapBtn.type = "button";
    chapBtn.id = "clipCelebChaptersBtn";
    chapBtn.className = "btn btn-teal btn-sm";
    chapBtn.textContent = "Auto-Build YouTube Chapters";
    chapBtn.addEventListener("click", () => {
      generateTimelineChapters();
      const prevEl = document.getElementById("clipChaptersPreview");
      if (prevEl && typeof prevEl.scrollIntoView === "function") {
        prevEl.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }
    });

    const vaultBtn = document.createElement("button");
    vaultBtn.type = "button";
    vaultBtn.className = "btn btn-ghost btn-sm";
    vaultBtn.textContent = "Open in My Vault";
    vaultBtn.addEventListener("click", () => {
      pausePreviewMedia();
      App.setTab("vault");
    });

    actions.appendChild(dlBtn);
    actions.appendChild(chapBtn);
    actions.appendChild(vaultBtn);
    box.appendChild(actions);

    // R35: 1-Tap Attach to My YouTube Video inside Post-Render Celebration Card
    const attachBox = document.createElement("div");
    attachBox.className = "clip-attach-box";
    const attachLbl = document.createElement("label");
    attachLbl.className = "field-label-sm";
    attachLbl.setAttribute("for", "clipAttachProjSelect");
    attachLbl.textContent = "Next Step: Attach to a YouTube Video Project";
    attachBox.appendChild(attachLbl);

    const projects = Array.isArray(App.state.projects) ? App.state.projects : [];
    const attachRow = document.createElement("div");
    attachRow.className = "clip-stack-actions";

    const projSel = document.createElement("select");
    projSel.id = "clipAttachProjSelect";
    projSel.className = "select-input";
    if (!projects.length) {
      const opt = document.createElement("option");
      opt.value = "";
      opt.textContent = "Create a video project in YouTube Studio first...";
      projSel.appendChild(opt);
    } else {
      projects.forEach((p) => {
        const opt = document.createElement("option");
        opt.value = String(p.id || "");
        opt.textContent = scrubLabel(p.title || p.id || "Untitled Video", 56);
        projSel.appendChild(opt);
      });
    }

    const attachBtn = document.createElement("button");
    attachBtn.type = "button";
    attachBtn.id = "clipAttachProjBtn";
    attachBtn.className = "btn btn-primary btn-sm";
    attachBtn.disabled = !projects.length;
    attachBtn.textContent = "Attach to My YouTube Video";

    const attachNote = document.createElement("p");
    attachNote.id = "clipAttachStatus";
    attachNote.className = "helper-note hidden";

    attachBtn.addEventListener("click", async () => {
      const pid = projSel.value || "";
      if (!pid) {
        App.toast("Pick a YouTube video project first!", "warn");
        return;
      }
      attachBtn.disabled = true;
      attachBtn.textContent = "Attaching...";
      const res = await App.api("/api/aux/youtube/projects/" + encodeURIComponent(pid) + "/attach-video", {
        method: "POST",
        body: { video_vault_id: String(item.id) },
      });
      if (res.ok && res.data && res.data.ok) {
        const matched = projects.find((p) => String(p.id) === pid);
        const pName = (matched && matched.title) ? scrubLabel(matched.title, 48) : "your video";
        attachBtn.textContent = "Attached \u2713";
        attachNote.textContent = "Attached to " + pName + "! Ready for Drop Kit and YouTube Upload.";
        attachNote.classList.remove("hidden");
        App.orbAction("success", "boom", "Attached to YouTube!");
        App.toast("Attached to " + pName + "!", "success");
        if (App.modules.youtube && App.modules.youtube.loadProjects) {
          await App.modules.youtube.loadProjects();
        }
      } else {
        attachBtn.disabled = false;
        attachBtn.textContent = "Attach to My YouTube Video";
        const errMsg = (res.data && (res.data.message || res.data.error)) || "Could not attach right now. Try again!";
        App.toast(String(errMsg), "warn");
      }
    });

    attachRow.appendChild(projSel);
    attachRow.appendChild(attachBtn);
    attachBox.appendChild(attachRow);
    attachBox.appendChild(attachNote);
    box.appendChild(attachBox);
  }

  /* ========================
     R39: TIMELINE-TO-YOUTUBE CHAPTERS BUILDER (Pure DOM textContent)
     ======================== */
  function formatMmSs(sec) {
    const total = Math.max(0, Math.floor(Number(sec) || 0));
    const mins = Math.floor(total / 60);
    const rem = total % 60;
    const mm = mins < 10 ? ("0" + mins) : String(mins);
    const ss = rem < 10 ? ("0" + rem) : String(rem);
    return mm + ":" + ss;
  }

  function parseChapterLine(line) {
    const clean = scrubLabel(line, 96);
    const m = clean.match(/^(\d{1,2}):([0-5]\d)\s+(.+)$/);
    if (!m) return null;
    const secs = Number(m[1]) * 60 + Number(m[2]);
    const title = scrubLabel(m[3], 64);
    if (!title) return null;
    return { sec: secs, line: formatMmSs(secs) + " " + title, title };
  }

  function isStrictYoutubeChaptersValid(parsedStops, durationSecs) {
    if (!Array.isArray(parsedStops) || parsedStops.length < 3) return false;
    if (parsedStops[0].sec !== 0) return false;
    for (let i = 1; i < parsedStops.length; i += 1) {
      if (parsedStops[i].sec - parsedStops[i - 1].sec < 10) return false;
    }
    const dur = Number(durationSecs) || 0;
    if (dur < 30) return false;
    if (parsedStops[parsedStops.length - 1].sec > dur - 10) return false;
    return true;
  }

  function buildTimelineChapters() {
    const stops = [{ sec: 0, title: "Intro" }];
    let cursor = 0;

    clipState.segments.forEach((seg, idx) => {
      const raw = Math.max(0.2, (seg.out_sec || seg.duration || 1) - (seg.in_sec || 0));
      const baseDur = raw / clampNum(seg.speed, 0.5, 4, 1);
      if (idx > 0) {
        const cleanStem = scrubLabel(String(seg.label || "").replace(/\.[a-z0-9]{2,4}$/i, ""), 42) || ("Part " + (idx + 1));
        stops.push({ sec: Math.round(cursor), title: cleanStem });
      }
      if (seg.instant_replay) {
        stops.push({ sec: Math.round(cursor + baseDur), title: "Slow-Mo Replay" });
      }
      cursor += baseDur + (seg.instant_replay ? (raw / 0.5) : 0);
    });

    clipState.captions.forEach((cap) => {
      const sec = Math.max(0, Math.round(Number(cap.start_sec) || 0));
      if (sec >= 1) {
        const near = stops.some((s) => Math.abs(s.sec - sec) < 2);
        if (!near) {
          stops.push({ sec, title: scrubLabel(cap.text, 42) || "Highlight" });
        }
      }
    });

    stops.sort((a, b) => a.sec - b.sec);
    const deduped = [];
    const seen = new Set();
    stops.forEach((st) => {
      if (seen.has(st.sec)) return;
      seen.add(st.sec);
      deduped.push(formatMmSs(st.sec) + " " + scrubLabel(st.title, 56));
    });

    const totalDuration = round1(Math.max(cursor, estimateOutputSeconds()));
    return {
      chapters: deduped.slice(0, 25),
      duration_secs: totalDuration,
    };
  }

  function generateTimelineChapters() {
    const built = buildTimelineChapters();
    clipState.generatedChaptersText = built.chapters.join("\n");
    clipState.generatedChaptersDuration = built.duration_secs;
    clipState.chaptersNote = "";
    renderChaptersBuilderPanel();
    const cnt = built.chapters.length;
    App.toast("Built " + cnt + " YouTube chapter " + (cnt === 1 ? "timestamp!" : "timestamps!"), "success");
    return built;
  }

  function renderChaptersBuilderPanel() {
    const box = document.getElementById("clipChaptersPreview");
    if (!box) return;
    box.textContent = "";

    if (!clipState.generatedChaptersText) {
      box.classList.add("hidden");
      return;
    }
    box.classList.remove("hidden");

    const lbl = document.createElement("label");
    lbl.className = "field-label-sm";
    lbl.setAttribute("for", "clipChaptersTextarea");
    lbl.textContent = "Edit Your Chapters (one per line: MM:SS Title)";
    box.appendChild(lbl);

    const ta = document.createElement("textarea");
    ta.id = "clipChaptersTextarea";
    ta.className = "text-area";
    ta.rows = 4;
    ta.maxLength = 1800;
    ta.value = clipState.generatedChaptersText;
    ta.addEventListener("input", () => {
      clipState.generatedChaptersText = ta.value || "";
    });
    box.appendChild(ta);

    const projects = Array.isArray(App.state.projects) ? App.state.projects : [];
    const saveRow = document.createElement("div");
    saveRow.className = "clip-stack-actions";

    const projSel = document.createElement("select");
    projSel.id = "clipChaptersProjSelect";
    projSel.className = "select-input";
    const attachSel = document.getElementById("clipAttachProjSelect");
    const preferredPid = attachSel ? attachSel.value : "";

    if (!projects.length) {
      const opt = document.createElement("option");
      opt.value = "";
      opt.textContent = "Create a YouTube video project first...";
      projSel.appendChild(opt);
    } else {
      projects.forEach((p) => {
        const opt = document.createElement("option");
        opt.value = String(p.id || "");
        opt.textContent = scrubLabel(p.title || p.id || "Untitled Video", 52);
        projSel.appendChild(opt);
      });
      if (preferredPid && projects.some((p) => String(p.id) === preferredPid)) {
        projSel.value = preferredPid;
      }
    }

    const saveBtn = document.createElement("button");
    saveBtn.type = "button";
    saveBtn.id = "clipSaveChaptersBtn";
    saveBtn.className = "btn btn-primary btn-sm";
    saveBtn.disabled = !projects.length || clipState.chaptersSaving;
    saveBtn.textContent = clipState.chaptersSaving ? "Saving..." : "Save Chapters";

    saveBtn.addEventListener("click", async () => {
      const pid = projSel.value || "";
      if (!pid) {
        App.toast("Pick a YouTube video project first!", "warn");
        return;
      }
      const lines = String(ta.value || "")
        .split(/\r?\n/)
        .map((l) => l.trim())
        .filter(Boolean);
      const parsed = lines.map(parseChapterLine).filter(Boolean).slice(0, 25);
      if (!parsed.length) {
        App.toast("Add at least one chapter line like 00:00 Intro!", "warn");
        return;
      }

      const chapterStrings = parsed.map((p) => p.line);
      const dur = Math.max(clipState.generatedChaptersDuration, estimateOutputSeconds());
      const useStrict = isStrictYoutubeChaptersValid(parsed, dur);

      clipState.chaptersSaving = true;
      clipState.chaptersNote = "";
      renderChaptersBuilderPanel();

      let res;
      if (useStrict) {
        res = await App.api("/api/aux/youtube/projects/" + encodeURIComponent(pid) + "/chapters", {
          method: "POST",
          body: { chapters: chapterStrings, duration_secs: dur },
        });
      } else {
        res = await App.api("/api/aux/youtube/projects/" + encodeURIComponent(pid), {
          method: "PATCH",
          body: { chapters: chapterStrings },
        });
      }

      clipState.chaptersSaving = false;
      if (res.ok && res.data && res.data.ok) {
        clipState.chaptersNote = useStrict
          ? "Saved YouTube chapters to your video project!"
          : "Saved for Short! (YouTube chapters need 3+ stops, 10s+ apart for long videos.)";
        App.toast(useStrict ? "Chapters saved to your YouTube video!" : "Chapters saved for your Short!", "success");
        if (App.modules.youtube && App.modules.youtube.loadProjects) {
          await App.modules.youtube.loadProjects();
        }
      } else {
        clipState.chaptersNote = String((res.data && (res.data.message || res.data.error)) || "Could not save chapters right now.");
        App.toast(clipState.chaptersNote, "warn");
      }
      renderChaptersBuilderPanel();
    });

    saveRow.appendChild(projSel);
    saveRow.appendChild(saveBtn);
    box.appendChild(saveRow);

    if (clipState.chaptersNote) {
      const note = document.createElement("p");
      note.id = "clipChaptersStatus";
      note.className = "helper-note";
      note.textContent = clipState.chaptersNote;
      box.appendChild(note);
    }
  }

  async function handleBuildVideo() {
    if (clipState.busy) return;
    if (!clipState.segments.length) {
      App.toast("Add at least 1 clip before building your video!", "warn");
      return;
    }

    // Backend render cap: total FFmpeg inputs <= 16
    const hasVo = Boolean(clipState.vo.vault_id || (clipState.vo.file && clipState.vo.kept));
    const hasPip = Boolean(clipState.pip.mode !== "off" && (clipState.pip.vault_id || clipState.pip.file));
    const totalInputs =
      clipState.segments.length +
      (clipState.bgmVaultId ? 1 : 0) +
      (hasVo ? 1 : 0) +
      (hasPip ? 1 : 0) +
      Math.min(CLIP_MAX_SFX_HITS, clipState.sfxHits.length) +
      Math.min(CLIP_MAX_CAPTIONS, clipState.captions.length);
    if (totalInputs > 16) {
      App.toast("Too many layers at once (max 16 total). Remove a couple SFX hits or captions and try again!", "warn");
      return;
    }

    stopAllCaptureHardware(false);
    clipState.busy = true;
    clipState.abortRequested = false;
    pausePreviewMedia();
    renderTrimAndEffectControls();
    setStatus("Uploading clips safely in 4 MB chunks...", "info");
    setProgress(2, "Getting media ready...");

    try {
      const uploadQueue = [];
      clipState.segments.forEach((seg) => {
        if (!seg.vault_id && seg.file) uploadQueue.push({ target: seg, kind: "video_clip", label: "clip" });
      });
      if (clipState.vo.file && clipState.vo.kept && !clipState.vo.vault_id) {
        uploadQueue.push({ target: clipState.vo, kind: "voice_over", label: "voice-over" });
      }
      if (clipState.pip.mode !== "off" && clipState.pip.file && !clipState.pip.vault_id) {
        uploadQueue.push({ target: clipState.pip, kind: "video_clip", label: "facecam PiP" });
      }

      for (let i = 0; i < uploadQueue.length; i += 1) {
        const job = uploadQueue[i];
        await uploadLocalClipResumable(job.target, (pct) => {
          const overall = Math.round(((i + pct / 100) / Math.max(1, uploadQueue.length)) * 70);
          setProgress(overall, "Uploading " + job.label + " " + (i + 1) + "/" + uploadQueue.length + " (" + pct + "%)...");
        }, job.kind);
      }

      setStatus("Stitching your clips, voice-over, effects, and captions...", "info");
      setProgress(80, "Rendering your MP4 video...");

      const payload = buildRenderPayload({ includeCaptionPngs: true });
      const renderRes = await App.api("/api/aux/clips/render", {
        method: "POST",
        body: payload,
      });

      if (!renderRes.ok || !renderRes.data) {
        throw new Error((renderRes.data && (renderRes.data.message || renderRes.data.error)) || "Could not build that video right now.");
      }

      const item = renderRes.data.item || {
        id: renderRes.data.vault_id || "",
        title: payload.title,
        urls: renderRes.data.urls || {},
      };
      clipState.lastResult = item;
      setProgress(100, "Video ready!");
      setStatus("Awesome! Your video is ready and saved in My Vault!", "ok");
      renderBuildResult(item);
      App.orbAction("success", "boom", "Video built!");
      App.toast("Awesome! Your edited video is ready in My Vault!", "success");

      if (App.modules.studio && App.modules.studio.loadVault) {
        await App.modules.studio.loadVault();
      }
      if (App.modules.youtube && App.modules.youtube.loadProjects) {
        await App.modules.youtube.loadProjects();
      }
    } catch (err) {
      setProgress(null, "");
      setStatus(String((err && err.message) || "Could not finish building right now."), "error");
      App.toast(String((err && err.message) || "Could not finish building right now."), "error");
    } finally {
      clipState.busy = false;
      clipState.activeUploadId = "";
      renderTrimAndEffectControls();
    }
  }

  let stageDragDepth = 0;

  function clearStageDragOver() {
    stageDragDepth = 0;
    const stage = document.getElementById("clipVideoStage");
    if (stage) stage.classList.remove("is-dragover");
  }

  function onClose() {
    clearStageDragOver();
    stopAllCaptureHardware(false);
    pausePreviewMedia();
  }

  function onLock() {
    clearStageDragOver();
    stopAllCaptureHardware(true);
    pausePreviewMedia();
    clearStoredDraft();
    const allBlobUrls = new Set();
    clipState.segments.forEach((s) => { if (s && s.blobUrl) allBlobUrls.add(s.blobUrl); });
    clipUndoStack.forEach((snap) => {
      if (snap && Array.isArray(snap.segments)) {
        snap.segments.forEach((s) => { if (s && s.blobUrl) allBlobUrls.add(s.blobUrl); });
      }
    });
    clipUndoStack = [];
    clipState.segments = [];
    allBlobUrls.forEach(revokeUrlSafe);
    syncUndoButton();
    clipState.selectedIdx = -1;
    clipState.bgmVaultId = "";
    clipState.vo.vault_id = "";
    clipState.pip.vault_id = "";
    clipState.pip.mode = "off";
    clipState.sfxHits = [];
    clipState.captions = [];
    clipState.activeTemplateId = "";
    clipState.generatedChaptersText = "";
    clipState.generatedChaptersDuration = 0;
    clipState.chaptersNote = "";
    clipState.coachAdvice = null;
    clipState.lastResult = null;
    renderBuildResult(null);
    renderChaptersBuilderPanel();
    renderCoachAdvice(null);
    syncDraftResumeBar();
    setStatus("", "");
    setProgress(null, "");
    renderClipStudioUi({ reloadVideo: true });
  }

  function openClipStudio(opts) {
    const options = opts || {};
    if (!options.skipTabSwitch && App.setTab) {
      App.setTab("clips");
      return;
    }
    syncVaultMedia();
    loadCapabilities();
    loadTemplates();
    syncDraftResumeBar();
    renderClipStudioUi({ reloadVideo: false });
  }

  function isEditableTarget(el) {
    if (!el || el.nodeType !== 1) return false;
    const tag = String(el.tagName || "").toUpperCase();
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return true;
    if (el.isContentEditable) return true;
    if (typeof el.closest === "function" && el.closest("input, textarea, select, [contenteditable='true'], [contenteditable='']")) {
      return true;
    }
    return false;
  }

  function isClipStudioVisible() {
    const portal = document.getElementById("portal");
    const clipsTab = document.getElementById("tab-clips");
    const card = document.getElementById("clipStudioCard");
    if (!portal || portal.classList.contains("hidden")) return false;
    if (!clipsTab || !clipsTab.classList.contains("is-active")) return false;
    if (!card || card.classList.contains("hidden")) return false;
    if (document.querySelector(".modal-backdrop:not(.hidden)")) return false;
    return true;
  }

  function handleClipKeydown(e) {
    if (!e || e.repeat || clipState.busy) return;
    if (!isClipStudioVisible()) return;
    if (isEditableTarget(e.target)) return;

    const key = String(e.key || "");
    const lower = key.toLowerCase();

    // Ctrl+Z / Cmd+Z: Undo last Clip Studio edit
    if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && lower === "z") {
      if (clipUndoStack.length > 0) {
        e.preventDefault();
        undoLastEdit();
      }
      return;
    }

    if (e.ctrlKey || e.metaKey || e.altKey) return;

    const vid = document.getElementById("clipPreviewVideo");
    const seg = getSelectedSegment();

    // Space: Play / Pause preview video
    if (e.code === "Space" || key === " ") {
      if (vid && seg) {
        e.preventDefault();
        if (vid.paused) {
          try {
            const p = vid.play();
            if (p && p.catch) p.catch(() => {});
          } catch (_err) {}
        } else {
          try { vid.pause(); } catch (_err) {}
        }
      }
      return;
    }

    // [ : Set trim Start at current playhead
    if (key === "[" && vid && seg) {
      e.preventDefault();
      seg.in_sec = round1(clampNum(vid.currentTime, 0, Math.max(0, seg.out_sec - 0.2), 0));
      renderSequenceStrip();
      renderTrimAndEffectControls();
      App.toast("Start set to " + formatSecLabel(seg.in_sec), "info");
      return;
    }

    // ] : Set trim End at current playhead
    if (key === "]" && vid && seg) {
      e.preventDefault();
      seg.out_sec = round1(clampNum(vid.currentTime, seg.in_sec + 0.2, Math.max(seg.in_sec + 0.2, seg.duration), seg.duration));
      renderSequenceStrip();
      renderTrimAndEffectControls();
      App.toast("End set to " + formatSecLabel(seg.out_sec), "info");
    }
  }

  function bindEvents() {
    document.addEventListener("keydown", handleClipKeydown);

    // Stop mic & camera tracks if tab goes to background!
    document.addEventListener("visibilitychange", () => {
      if (document.hidden) {
        stopAllCaptureHardware(false);
        pausePreviewMedia();
        renderVoiceControls();
        renderPipControls();
      }
    });

    const fileBtn = document.getElementById("clipAddFileBtn");
    const stageUploadBtn = document.getElementById("clipStageUploadBtn");
    const fileInput = document.getElementById("clipFileInput");
    const openFilePicker = () => {
      if (!fileInput) return;
      fileInput.value = "";
      fileInput.click();
    };
    if (fileBtn && fileInput) {
      fileBtn.addEventListener("click", openFilePicker);
    }
    if (stageUploadBtn && fileInput) {
      stageUploadBtn.addEventListener("click", openFilePicker);
    }
    if (fileInput) {
      fileInput.addEventListener("change", () => {
        if (fileInput.files && fileInput.files.length) {
          addLocalFiles(fileInput.files);
        }
      });
    }

    // Drag-and-drop gameplay video upload onto preview stage
    const videoStage = document.getElementById("clipVideoStage");
    if (videoStage) {
      videoStage.addEventListener("dragenter", (e) => {
        e.preventDefault();
        stageDragDepth += 1;
        videoStage.classList.add("is-dragover");
      });
      videoStage.addEventListener("dragover", (e) => {
        e.preventDefault();
        if (e.dataTransfer) {
          e.dataTransfer.dropEffect = "copy";
        }
        videoStage.classList.add("is-dragover");
      });
      videoStage.addEventListener("dragleave", (e) => {
        e.preventDefault();
        stageDragDepth = Math.max(0, stageDragDepth - 1);
        if (stageDragDepth === 0) {
          videoStage.classList.remove("is-dragover");
        }
      });
      videoStage.addEventListener("drop", (e) => {
        e.preventDefault();
        clearStageDragOver();
        if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length) {
          addLocalFiles(e.dataTransfer.files);
        }
      });
    }

    const undoBtn = document.getElementById("clipUndoBtn");
    if (undoBtn) {
      undoBtn.addEventListener("click", () => undoLastEdit());
    }
    const clearProjBtn = document.getElementById("clipClearProjectBtn");
    if (clearProjBtn) {
      clearProjBtn.addEventListener("click", () => clearProjectWork());
    }

    const addVaultBtn = document.getElementById("clipAddVaultBtn");
    const vaultPicker = document.getElementById("clipVaultPicker");
    if (addVaultBtn && vaultPicker) {
      addVaultBtn.addEventListener("click", () => {
        addVaultClip(vaultPicker.value || "");
      });
    }

    document.querySelectorAll("[data-clip-tab]").forEach((btn) => {
      btn.addEventListener("click", () => {
        selectToolTab(btn.getAttribute("data-clip-tab") || "clips");
      });
    });

    const vid = document.getElementById("clipPreviewVideo");
    const aud = document.getElementById("clipBgmAudio");
    if (vid) {
      vid.addEventListener("loadedmetadata", () => {
        const seg = getSelectedSegment();
        if (!seg || vid.getAttribute("data-seg-id") !== seg.localId) return;
        const dur = Number(vid.duration);
        if (Number.isFinite(dur) && dur > 0.2) {
          const wasUnknown = !seg.durationKnown;
          seg.duration = round1(dur);
          seg.durationKnown = true;
          if (wasUnknown || seg.out_sec > seg.duration) seg.out_sec = seg.duration;
          if (seg.in_sec >= seg.out_sec) seg.in_sec = 0;
          renderSequenceStrip();
          renderTrimAndEffectControls();
        }
      });

      vid.addEventListener("timeupdate", () => {
        const seg = getSelectedSegment();
        if (seg) {
          if (vid.currentTime < seg.in_sec - 0.05) {
            vid.currentTime = seg.in_sec;
          } else if (seg.out_sec > seg.in_sec && vid.currentTime >= seg.out_sec) {
            vid.pause();
            vid.currentTime = seg.in_sec;
            if (aud) { try { aud.pause(); } catch (_err) {} }
          }
        }
        syncTransportBar();
        const ph = document.querySelector(".clip-vt-playhead");
        if (ph && seg) {
          const s0 = Number(seg.in_sec || 0);
          const d0 = Math.max(0.4, Number(seg.out_sec || seg.duration || 1) - s0);
          ph.style.left = (clampNum((vid.currentTime - s0) / d0, 0, 1, 0) * 100).toFixed(1) + "%";
        }
        renderLivePreviewOverlay();
      });

      vid.addEventListener("seeked", () => {
        syncTransportBar();
        renderVisualTimeline();
        renderLivePreviewOverlay();
      });

      vid.addEventListener("pause", () => {
        syncTransportBar();
      });

      vid.addEventListener("play", () => {
        syncTransportBar();
        const seg = getSelectedSegment();
        if (seg) {
          vid.playbackRate = clampNum(seg.speed, 0.5, 4, 1);
          if (vid.currentTime < seg.in_sec || vid.currentTime >= seg.out_sec) {
            vid.currentTime = seg.in_sec;
          }
        }
        if (aud && clipState.bgmVaultId && !clipState.vo.recording) {
          aud.volume = clampNum(clipState.bgmVolume, 0, 1, 0.25);
          try {
            aud.currentTime = 0;
            const p = aud.play();
            if (p && p.catch) p.catch(() => {});
          } catch (_err) {}
        }
      });

      vid.addEventListener("pause", () => {
        if (aud) { try { aud.pause(); } catch (_err) {} }
      });
    }

    const inRange = document.getElementById("clipInRange");
    const outRange = document.getElementById("clipOutRange");
    if (inRange) {
      inRange.addEventListener("input", () => {
        const seg = getSelectedSegment();
        if (!seg) return;
        const val = round1(clampNum(inRange.value, 0, Math.max(0, seg.out_sec - 0.2), 0));
        seg.in_sec = val;
        if (vid && Number.isFinite(vid.duration)) vid.currentTime = val;
        renderSequenceStrip();
        renderTrimAndEffectControls();
      });
    }
    if (outRange) {
      outRange.addEventListener("input", () => {
        const seg = getSelectedSegment();
        if (!seg) return;
        const val = round1(clampNum(outRange.value, seg.in_sec + 0.2, Math.max(seg.in_sec + 0.2, seg.duration), seg.duration));
        seg.out_sec = val;
        renderSequenceStrip();
        renderTrimAndEffectControls();
      });
    }

    const setStartBtn = document.getElementById("clipSetStartBtn");
    if (setStartBtn && vid) {
      setStartBtn.addEventListener("click", () => {
        const seg = getSelectedSegment();
        if (!seg) return;
        seg.in_sec = round1(clampNum(vid.currentTime, 0, Math.max(0, seg.out_sec - 0.2), 0));
        renderSequenceStrip();
        renderTrimAndEffectControls();
      });
    }
    const setEndBtn = document.getElementById("clipSetEndBtn");
    if (setEndBtn && vid) {
      setEndBtn.addEventListener("click", () => {
        const seg = getSelectedSegment();
        if (!seg) return;
        seg.out_sec = round1(clampNum(vid.currentTime, seg.in_sec + 0.2, Math.max(seg.in_sec + 0.2, seg.duration), seg.duration));
        renderSequenceStrip();
        renderTrimAndEffectControls();
      });
    }

    document.querySelectorAll("[data-clip-speed]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const seg = getSelectedSegment();
        if (!seg) return;
        const sp = Number(btn.getAttribute("data-clip-speed") || 1);
        if (CLIP_ALLOWED_SPEEDS.indexOf(sp) === -1) return;
        seg.speed = sp;
        if (vid) vid.playbackRate = sp;
        renderSequenceStrip();
        renderTrimAndEffectControls();
      });
    });

    const replayToggle = document.getElementById("clipReplayToggle");
    if (replayToggle) {
      replayToggle.addEventListener("click", () => {
        const seg = getSelectedSegment();
        if (!seg) return;
        seg.instant_replay = !seg.instant_replay;
        renderSequenceStrip();
        renderTrimAndEffectControls();
      });
    }

    const zoomToggle = document.getElementById("clipZoomToggle");
    if (zoomToggle) {
      zoomToggle.addEventListener("click", () => {
        const seg = getSelectedSegment();
        if (!seg) return;
        seg.zoom = seg.zoom > 1.01 ? 1.0 : 1.35;
        syncPreviewVideoElement(false);
        renderSequenceStrip();
        renderTrimAndEffectControls();
      });
    }

    // R31: Voice-Over Controls
    const voStartBtn = document.getElementById("clipVoStartBtn");
    if (voStartBtn) voStartBtn.addEventListener("click", () => startVoiceOverCountdown());
    const voStopBtn = document.getElementById("clipVoStopBtn");
    if (voStopBtn) {
      voStopBtn.addEventListener("click", () => {
        stopMicHardware(false);
        renderVoiceControls();
      });
    }
    const voClearBtn = document.getElementById("clipVoClearBtn");
    if (voClearBtn) {
      voClearBtn.addEventListener("click", () => {
        stopMicHardware(true);
        clipState.vo.vault_id = "";
        const sel = document.getElementById("clipVoVaultSelect");
        if (sel) sel.value = "";
        renderVoiceControls();
        renderTrimAndEffectControls();
      });
    }
    const voVaultSel = document.getElementById("clipVoVaultSelect");
    if (voVaultSel) {
      voVaultSel.addEventListener("change", () => {
        if (voVaultSel.value) {
          stopMicHardware(true);
          clipState.vo.vault_id = voVaultSel.value;
        } else {
          clipState.vo.vault_id = "";
        }
        renderVoiceControls();
        renderTrimAndEffectControls();
      });
    }
    document.querySelectorAll("[data-vo-preset]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const p = btn.getAttribute("data-vo-preset") || "clean";
        if (VO_PRESETS.indexOf(p) !== -1) {
          clipState.vo.preset = p;
          renderVoiceControls();
        }
      });
    });
    const voOffsetInp = document.getElementById("clipVoOffsetInput");
    if (voOffsetInp) {
      voOffsetInp.addEventListener("input", () => {
        clipState.vo.offset_sec = round1(clampNum(voOffsetInp.value, 0, 300, 0));
      });
    }
    const voVolRange = document.getElementById("clipVoVolRange");
    if (voVolRange) {
      voVolRange.addEventListener("input", () => {
        clipState.vo.volume = clampNum(Number(voVolRange.value) / 100, 0.2, 1.5, 1.0);
        renderVoiceControls();
      });
    }

    // R31: PiP Controls + SFX Hits
    const camStartBtn = document.getElementById("clipCamStartBtn");
    if (camStartBtn) camStartBtn.addEventListener("click", () => startWebcamRecording());
    const camStopBtn = document.getElementById("clipCamStopBtn");
    if (camStopBtn) {
      camStopBtn.addEventListener("click", () => {
        stopCamHardware(false);
        renderPipControls();
      });
    }
    const pipClearBtn = document.getElementById("clipPipClearBtn");
    if (pipClearBtn) {
      pipClearBtn.addEventListener("click", () => {
        stopCamHardware(true);
        clipState.pip.mode = "off";
        clipState.pip.vault_id = "";
        clipState.pip.label = "";
        const sel = document.getElementById("clipPipVaultSelect");
        if (sel) sel.value = "";
        renderPipControls();
        renderTrimAndEffectControls();
      });
    }
    const pipSel = document.getElementById("clipPipVaultSelect");
    if (pipSel) {
      pipSel.addEventListener("change", () => {
        if (pipSel.value) {
          stopCamHardware(true);
          clipState.pip.vault_id = pipSel.value;
          const found = App.state.vaultItems.find((v) => v.id === pipSel.value);
          clipState.pip.label = scrubLabel((found && found.title) || pipSel.value, 36);
          if (clipState.pip.mode === "off") clipState.pip.mode = "corner";
        } else {
          clipState.pip.vault_id = "";
          if (!clipState.pip.file) clipState.pip.mode = "off";
        }
        renderPipControls();
        renderTrimAndEffectControls();
      });
    }
    document.querySelectorAll("[data-pip-mode]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const m = btn.getAttribute("data-pip-mode") || "off";
        clipState.pip.mode = (m === "corner" || m === "shorts_split") ? m : "off";
        if (clipState.pip.mode === "shorts_split") {
          clipState.aspect = "9:16";
          syncPreviewVideoElement(false);
        }
        renderPipControls();
        renderTrimAndEffectControls();
        updateToolTabLabels();
        renderLivePreviewOverlay();
      });
    });
    document.querySelectorAll("[data-pip-corner]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const c = btn.getAttribute("data-pip-corner") || "tr";
        if (PIP_CORNERS.indexOf(c) !== -1) {
          clipState.pip.corner = c;
          renderPipControls();
          renderLivePreviewOverlay();
        }
      });
    });
    document.querySelectorAll("[data-pip-size]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const s = btn.getAttribute("data-pip-size") || "medium";
        if (PIP_SIZES.indexOf(s) !== -1) {
          clipState.pip.size = s;
          renderPipControls();
          renderLivePreviewOverlay();
        }
      });
    });
    document.querySelectorAll("[data-pip-border]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const b = btn.getAttribute("data-pip-border") || "purple";
        if (PIP_BORDERS.indexOf(b) !== -1) {
          clipState.pip.border = b;
          renderPipControls();
          renderLivePreviewOverlay();
        }
      });
    });

    const sfxDropBtn = document.getElementById("clipSfxDropBtn");
    const sfxSel = document.getElementById("clipSfxSelect");
    if (sfxDropBtn && sfxSel) {
      sfxDropBtn.addEventListener("click", () => {
        addSfxHitAtPlayhead(sfxSel.value || "");
      });
    }
    const sfxVolRange = document.getElementById("clipSfxVolRange");
    if (sfxVolRange) {
      sfxVolRange.addEventListener("input", () => {
        clipState.sfxVolume = clampNum(Number(sfxVolRange.value) / 100, 0.1, 1.2, 0.8);
        renderSfxHitsList();
      });
    }

    // R31 + R33: Pop Captions Controls + 1-Tap Playhead Stamp
    const capUseTimeBtn = document.getElementById("clipCapUseTimeBtn");
    if (capUseTimeBtn) {
      capUseTimeBtn.addEventListener("click", () => {
        const curT = round1(clampNum(vid && Number.isFinite(vid.currentTime) ? vid.currentTime : 0, 0, 299.5, 0));
        const endT = round1(clampNum(curT + 2.5, curT + 0.5, 300, curT + 2.5));
        const stInp = document.getElementById("clipCapStartInput");
        const enInp = document.getElementById("clipCapEndInput");
        if (stInp) stInp.value = String(curT);
        if (enInp) enInp.value = String(endT);
        App.toast("Stamped " + formatSecLabel(curT) + " to " + formatSecLabel(endT) + "!", "info");
      });
    }
    document.querySelectorAll("[data-cap-preset]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const txt = btn.getAttribute("data-cap-preset") || "";
        const inp = document.getElementById("clipCapTextInput");
        if (inp) inp.value = txt;
        if (addPopCaption(txt)) {
          App.toast("Added Pop Caption: " + txt, "success");
        }
      });
    });
    const capAddBtn = document.getElementById("clipCapAddBtn");
    if (capAddBtn) {
      capAddBtn.addEventListener("click", () => {
        const txtInp = document.getElementById("clipCapTextInput");
        const stInp = document.getElementById("clipCapStartInput");
        const enInp = document.getElementById("clipCapEndInput");
        const st = stInp && stInp.value !== "" ? Number(stInp.value) : undefined;
        const en = enInp && enInp.value !== "" ? Number(enInp.value) : undefined;
        if (addPopCaption(txtInp ? txtInp.value : "", st, en)) {
          if (txtInp) txtInp.value = "";
          App.toast("Added Pop Caption!", "success");
        }
      });
    }

    // Music & Build Controls
    document.querySelectorAll("[data-clip-aspect]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const asp = btn.getAttribute("data-clip-aspect") === "9:16" ? "9:16" : "16:9";
        clipState.aspect = asp;
        if (asp !== "9:16" && clipState.pip.mode === "shorts_split") {
          clipState.pip.mode = "corner";
          renderPipControls();
        }
        syncPreviewVideoElement(false);
        renderTrimAndEffectControls();
      });
    });

    document.querySelectorAll("[data-clip-transition]").forEach((btn) => {
      btn.addEventListener("click", () => {
        clipState.transition = btn.getAttribute("data-clip-transition") === "fade" ? "fade" : "cut";
        renderTrimAndEffectControls();
      });
    });

    const bgmSel = document.getElementById("clipBgmSelect");
    if (bgmSel) {
      bgmSel.addEventListener("change", () => {
        clipState.bgmVaultId = bgmSel.value || "";
        syncBgmAudioSource();
        renderTrimAndEffectControls();
      });
    }

    const volRange = document.getElementById("clipBgmVolume");
    if (volRange) {
      volRange.addEventListener("input", () => {
        clipState.bgmVolume = clampNum(Number(volRange.value) / 100, 0, 1, 0.25);
        if (aud) aud.volume = clipState.bgmVolume;
        renderTrimAndEffectControls();
      });
    }

    const duckBtn = document.getElementById("clipDuckToggle");
    if (duckBtn) {
      duckBtn.addEventListener("click", () => {
        clipState.voiceDucking = !clipState.voiceDucking;
        renderTrimAndEffectControls();
      });
    }

    const titleInp = document.getElementById("clipTitleInput");
    if (titleInp) {
      titleInp.addEventListener("input", () => {
        clipState.title = titleInp.value || "";
        scheduleDraftSave();
      });
    }

    const coachBtn = document.getElementById("clipCoachBtn");
    if (coachBtn) {
      coachBtn.addEventListener("click", () => askAuxCoach());
    }

    const autoChapBtn = document.getElementById("clipAutoChaptersBtn");
    if (autoChapBtn) {
      autoChapBtn.addEventListener("click", () => generateTimelineChapters());
    }

    const playPauseBtn = document.getElementById("clipPlayPauseBtn");
    if (playPauseBtn) {
      playPauseBtn.addEventListener("click", () => {
        const vid = document.getElementById("clipPreviewVideo");
        const seg = getSelectedSegment();
        if (!vid || !seg) return;
        if (vid.paused) {
          try {
            const pr = vid.play();
            if (pr && pr.catch) pr.catch(() => {});
          } catch (_err) {}
        } else {
          try { vid.pause(); } catch (_err) {}
        }
        syncTransportBar();
      });
    }

    const splitBtn = document.getElementById("clipSplitBtn");
    if (splitBtn) {
      splitBtn.addEventListener("click", () => splitSelectedClipAtPlayhead());
    }

    const buildBtn = document.getElementById("clipBuildBtn");
    if (buildBtn) {
      buildBtn.addEventListener("click", () => handleBuildVideo());
    }

    renderClipStudioUi({ reloadVideo: false });
  }

  App.modules.clips = {
    init: bindEvents,
    onUnlock() {
      syncVaultMedia();
      loadCapabilities();
      loadTemplates();
      syncDraftResumeBar();
    },
    onClose,
    onLock,
    syncVaultMedia,
    openClipStudio,
    loadTemplates,
    applyClipTemplate,
    saveClipDraftNow,
    readValidatedDraft,
    resumeSavedDraft,
    clearProjectWork,
    clearStoredDraft,
    addLocalFiles,
    addVaultClip,
    moveClip,
    duplicateClip,
    splitSelectedClipAtPlayhead,
    removeClip,
    undoLastEdit,
    addBuiltinSfxHitAtPlayhead,
    addSfxHitAtPlayhead,
    addPopCaption,
    renderCaptionRgbaPngBase64,
    renderBuildResult,
    buildTimelineChapters,
    generateTimelineChapters,
    askAuxCoach,
    stopAllCaptureHardware,
    selectToolTab,
    buildRenderPayload,
    uploadLocalClipResumable,
    getState() {
      return clipState;
    },
  };
})();
