/* AUX v2.0 Core App Shell, PIN Gate, and Ask AUX Personal Agent */
(() => {
  "use strict";

  const LAYER_LABELS = {
    creator_profile: "About Me",
    music_taste: "Music Vibe",
    youtube_channel: "YouTube",
    mycraft_world: "MyCraft World",
    ideas_and_goals: "Ideas & Goals",
  };

  const ENGINE_LABELS = {
    "aux-nod": "AUX Nod",
    "gpt-6-luna": "gpt-6-luna",
    local: "Local",
    starter: "Starter",
  };

  const STARTER_PROMPTS = [
    "Help me write a cool song",
    "Plan my next YouTube video",
    "Find tips for my Minecraft base",
  ];

  const HIGH_FIVE_LINES = [
    "High five! Ready to make something awesome!",
    "Boop! Want to cook up a new song or thumbnail?",
    "Sparkle boost! Tell me your next big YouTube idea!",
    "Voxel power at 100%! What are we building today?",
  ];

  const state = {
    authenticated: false,
    sessionId: "",
    csrfToken: "",
    nonce: "",
    pinLength: 4,
    setupRequired: false,
    setupTokenRequired: true,
    setupFirstPin: "",
    setupStep: "create",
    onboardingStep: 1,
    studioProfile: {
      creator_name: "Creator",
      channel_name: "Creator Studio",
      guardian_label: "Parent / Admin",
      world_name: "MyCraft World",
      mc_host: "play.example.test",
      mc_java_port: 25565,
      mc_bedrock_port: 19132,
      spawn_coords: "0, 64, 0",
      retention_days: 10,
    },
    pinBuffer: "",
    unlockBusy: false,
    activeTab: "ask",
    chatBusy: false,
    transcript: [],
    projects: [],
    vaultItems: [],
    memoryLayers: [],
    worlds: null,
    gateOrb: null,
    agentOrb: null,
    orbTapCount: 0,
    audioElements: new Set(),
    blobUrls: [],
  };

  const modules = {};

  function esc(val) {
    return String(val == null ? "" : val)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function safeUrl(raw) {
    const s = String(raw || "").trim();
    if (!s) return "";
    if (s.startsWith("/") && !s.startsWith("//")) return s;
    if (s.startsWith("./")) return s;
    return "";
  }

  let toastTimer = 0;

  function toast(message, tone) {
    const host = document.getElementById("toastHost");
    if (!host) return;
    if (toastTimer) {
      window.clearTimeout(toastTimer);
      toastTimer = 0;
    }
    host.replaceChildren();
    const node = document.createElement("div");
    node.className = "toast" + (tone ? " toast-" + tone : "");
    node.textContent = String(message || "");
    host.appendChild(node);
    toastTimer = window.setTimeout(() => {
      node.remove();
      toastTimer = 0;
    }, 3400);
  }

  function isVaultItemActive(v) {
    if (!v || typeof v !== "object") return false;
    if (v.expired === true || v.deleted === true) return false;
    if (v.pinned === true) return true;
    if (
      v.seconds_remaining !== null &&
      v.seconds_remaining !== undefined &&
      v.seconds_remaining !== ""
    ) {
      const rem = Number(v.seconds_remaining);
      if (Number.isFinite(rem) && rem <= 0) return false;
    }
    if (v.expires_at !== null && v.expires_at !== undefined && v.expires_at !== "") {
      const expMs = typeof v.expires_at === "number"
        ? (v.expires_at < 1e12 ? v.expires_at * 1000 : v.expires_at)
        : Date.parse(String(v.expires_at));
      if (Number.isFinite(expMs) && expMs <= Date.now()) return false;
    }
    return true;
  }

  function sortPinnedFirst(items) {
    if (!Array.isArray(items)) return [];
    const pinned = [];
    const rest = [];
    for (let i = 0; i < items.length; i += 1) {
      const it = items[i];
      if (it && it.pinned === true) {
        pinned.push(it);
      } else {
        rest.push(it);
      }
    }
    return pinned.concat(rest);
  }

  function orbAction(phase, impulseType, statusText) {
    if (state.agentOrb) {
      if (phase) state.agentOrb.setPhase(phase);
      if (impulseType) state.agentOrb.impulse({ type: impulseType });
    }
    const badge = document.getElementById("agentStatusBadge");
    if (badge && statusText) {
      badge.textContent = statusText;
      badge.className = "status-pill " + (phase === "blocked" ? "status-blush" : phase === "thinking" || phase === "acting" ? "status-purple" : "status-teal");
    }
  }

  function updateEngineBadge(statusObj) {
    if (!statusObj || typeof statusObj !== "object") return;
    const engine = String(statusObj.brain_engine || "").toLowerCase();
    const label = String(statusObj.brain_label || ENGINE_LABELS[engine] || "").trim();
    if (!label) return;
    const isSmart = engine === "gpt-6-luna" || engine === "aux-nod";
    const tip = "AUX Brain: " + label;

    // R16-A: Calm kid-friendly topbar status (never shout tech model jargon at an 11yo!)
    const topEl = document.getElementById("topbarEngineBadge");
    if (topEl) {
      topEl.textContent = "AUX Ready";
      topEl.className = "status-pill engine-badge " + (isSmart ? "status-teal" : "status-purple");
      topEl.setAttribute("data-engine", label);
      topEl.title = tip;
    }

    // Keep #agentEngineBadge DOM ID mounted & updated, tucked hidden from the Ask AUX hero
    const agentEl = document.getElementById("agentEngineBadge");
    if (agentEl) {
      agentEl.textContent = label;
      agentEl.className = "status-pill engine-badge hidden";
      agentEl.title = tip;
    }

    // Show technical model label calmly inside World -> My Brain footer
    const brainInfo = document.getElementById("brainEngineInfo");
    if (brainInfo) {
      brainInfo.textContent = "Brain engine: " + label;
      brainInfo.classList.remove("hidden");
    }
  }

  async function refreshEngineStatus() {
    const res = await api("/api/status", { allow401: true });
    if (res.ok && res.data) {
      updateEngineBadge(res.data);
    }
  }

  async function api(path, options) {
    const opts = options || {};
    const headers = Object.assign({ Accept: "application/json" }, opts.headers || {});
    if (state.sessionId) headers["X-Aux-Session"] = state.sessionId;
    if (state.csrfToken) headers["X-CSRF-Token"] = state.csrfToken;

    let body = opts.body;
    if (body && typeof body === "object" && !(body instanceof FormData)) {
      headers["Content-Type"] = "application/json";
      body = JSON.stringify(body);
    }

    const resp = await fetch(path, {
      method: opts.method || "GET",
      credentials: "same-origin",
      headers,
      body,
    });

    if (resp.status === 401 && !opts.allow401) {
      lockToGate("Time to unlock AUX again!");
      return { ok: false, status: 401, data: null };
    }

    let data = null;
    const ct = resp.headers.get("content-type") || "";
    if (ct.indexOf("application/json") !== -1) {
      try {
        data = await resp.json();
      } catch (_err) {
        data = null;
      }
    }

    return { ok: resp.ok, status: resp.status, data };
  }

  async function fetchBlobUrl(url) {
    const clean = safeUrl(url);
    if (!clean) return "";
    const headers = {};
    if (state.sessionId) headers["X-Aux-Session"] = state.sessionId;
    const resp = await fetch(clean, { credentials: "same-origin", headers });
    if (!resp.ok) return "";
    const blob = await resp.blob();
    const objUrl = URL.createObjectURL(blob);
    state.blobUrls.push(objUrl);
    return objUrl;
  }

  function attachMediaFallback(el, url) {
    const clean = safeUrl(url);
    if (!clean || !el) return;
    let triedFallback = false;
    el.addEventListener("error", async () => {
      if (triedFallback || !state.sessionId) return;
      triedFallback = true;
      const objUrl = await fetchBlobUrl(clean);
      if (objUrl) el.src = objUrl;
    });
    el.src = clean;
  }

  async function triggerDownload(url, fallbackName) {
    const clean = safeUrl(url);
    if (!clean) return;
    if (window.location.protocol === "https:") {
      const a = document.createElement("a");
      a.href = clean;
      if (fallbackName) a.download = fallbackName;
      a.rel = "noopener";
      document.body.appendChild(a);
      a.click();
      a.remove();
      return;
    }
    const objUrl = await fetchBlobUrl(clean);
    if (!objUrl) {
      toast("Could not download that file yet. Try again in a moment!", "warn");
      return;
    }
    const a = document.createElement("a");
    a.href = objUrl;
    a.download = fallbackName || "aux-download";
    document.body.appendChild(a);
    a.click();
    a.remove();
  }

  let takeoutBusy = false;

  async function downloadAllMyStuff(triggerBtn) {
    if (takeoutBusy) {
      toast("AUX is already packing your backup ZIP. Hang tight!", "info");
      return;
    }
    takeoutBusy = true;
    const allBtns = Array.from(document.querySelectorAll("[data-aux-takeout]"));
    const prevLabels = new Map();
    allBtns.forEach((b) => {
      prevLabels.set(b, b.textContent);
      b.disabled = true;
      b.textContent = "Packing backup .zip...";
    });
    orbAction("acting", "whirl", "Packing your backup...");

    try {
      const headers = { "Content-Type": "application/json" };
      if (state.sessionId) headers["X-Aux-Session"] = state.sessionId;
      if (state.csrfToken) headers["X-CSRF-Token"] = state.csrfToken;

      const resp = await fetch("/api/aux/takeout", {
        method: "POST",
        credentials: "same-origin",
        headers,
        body: "{}",
      });

      if (resp.status === 401) {
        lockToGate("Time to unlock AUX again!");
        return;
      }

      if (resp.status === 429) {
        let busyMsg = "A backup ZIP is already being built. Wait a moment and tap again!";
        try {
          const j = await resp.json();
          if (j && j.message) busyMsg = j.message;
        } catch (_err) {}
        toast(busyMsg, "warn");
        orbAction("idle", "", "Ready to create");
        return;
      }

      if (!resp.ok) {
        let errMsg = "Could not pack your backup ZIP right now. Try again!";
        try {
          const j = await resp.json();
          if (j && (j.message || j.error)) errMsg = j.message || j.error;
        } catch (_err) {}
        toast(errMsg, "error");
        orbAction("idle", "flinch", "Ready to create");
        return;
      }

      const exported = Number(resp.headers.get("X-Takeout-Exported-Files") || 0);
      const skipped = Number(resp.headers.get("X-Takeout-Skipped-Files") || 0);
      const blob = await resp.blob();
      const objUrl = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = objUrl;
      a.download = "aux-my-stuff-takeout.zip";
      a.rel = "noopener";
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.setTimeout(() => {
        try { URL.revokeObjectURL(objUrl); } catch (_err) {}
      }, 2000);

      orbAction("success", "boom", "Backup saved!");
      if (skipped > 0) {
        toast("Saved aux-my-stuff-takeout.zip! (" + exported + " files saved, " + skipped + " skipped - check MANIFEST.txt)", "success");
      } else {
        toast("Saved aux-my-stuff-takeout.zip! Check MANIFEST.txt for anything skipped.", "success");
      }
    } catch (_err) {
      toast("Could not reach AUX to build your backup ZIP right now.", "warn");
      orbAction("idle", "flinch", "Ready to create");
    } finally {
      takeoutBusy = false;
      allBtns.forEach((b) => {
        b.disabled = false;
        b.textContent = prevLabels.get(b) || "Download All My Stuff (.zip)";
      });
    }
  }

  function registerAudio(audio) {
    state.audioElements.add(audio);
  }

  function pauseAllAudio(exceptAudio) {
    state.audioElements.forEach((a) => {
      if (a !== exceptAudio && !a.paused) {
        a.pause();
      }
    });
  }

  function openLightbox(url, title) {
    const modal = document.getElementById("lightboxModal");
    const img = document.getElementById("lightboxImg");
    const heading = document.getElementById("lightboxTitle");
    if (!modal || !img) return;
    if (heading) heading.textContent = title || "Thumbnail Preview";
    attachMediaFallback(img, url);
    modal.classList.remove("hidden");
  }

  function closeLightbox() {
    const modal = document.getElementById("lightboxModal");
    if (modal) modal.classList.add("hidden");
  }

  /* ========================
     PIN GATE & AUTH
     ======================== */
  function renderPinDots(isError) {
    const dotsWrap = document.getElementById("pinDots");
    if (!dotsWrap) return;
    dotsWrap.classList.toggle("is-error", Boolean(isError));
    const dots = dotsWrap.querySelectorAll(".pin-dot");
    dots.forEach((dot, idx) => {
      dot.classList.toggle("is-filled", idx < state.pinBuffer.length);
    });
  }

  function shakePinDots() {
    const dotsWrap = document.getElementById("pinDots");
    if (!dotsWrap) return;
    dotsWrap.classList.remove("is-shake");
    void dotsWrap.offsetWidth;
    dotsWrap.classList.add("is-shake");
  }

  function setGateError(msg) {
    const el = document.getElementById("gateError");
    if (el) el.textContent = msg || "";
  }

  function syncGateSetupUi() {
    const titleEl = document.getElementById("gateTitle");
    const subEl = document.getElementById("gateSubtitle");
    const tokWrap = document.getElementById("pinSetupTokenWrap");
    if (state.setupRequired) {
      if (titleEl) titleEl.textContent = "Welcome to AUX!";
      if (subEl) {
        subEl.textContent = state.setupStep === "confirm"
          ? "Re-enter your new 4-digit PIN to confirm."
          : "Create your new 4-digit Studio PIN to begin setup.";
      }
      if (tokWrap) {
        if (state.setupTokenRequired) tokWrap.classList.remove("hidden");
        else tokWrap.classList.add("hidden");
      }
    } else {
      if (titleEl) titleEl.textContent = "Hey " + (state.studioProfile.creator_name || "Creator") + "!";
      if (subEl) subEl.textContent = "Enter your 4-digit PIN to open your creator studio.";
      if (tokWrap) tokWrap.classList.add("hidden");
    }
  }

  function applyStudioProfile(profile) {
    if (!profile || typeof profile !== "object") return;
    state.studioProfile = Object.assign({}, state.studioProfile, profile);
    const p = state.studioProfile;
    const gateTitle = document.getElementById("gateTitle");
    if (gateTitle && !state.setupRequired) {
      gateTitle.textContent = "Hey " + p.creator_name + "!";
    }
    const worldNav = document.querySelector('.desktop-nav .nav-pill[data-tab="world"] span');
    if (worldNav) worldNav.textContent = p.world_name + " & Brain";
    const heroLine = document.getElementById("agentHeroLine");
    if (heroLine) {
      heroLine.textContent = "Ready, " + p.creator_name + "! Tap an idea below or ask about songs, videos, or " + p.world_name + ".";
    }
    const ytBrand = document.querySelector(".brand-sub");
    if (ytBrand) ytBrand.textContent = p.channel_name || "Creator Studio";
  }

  function setOnboardingStep(step) {
    const n = Math.max(1, Math.min(3, Number(step) || 1));
    state.onboardingStep = n;
    document.querySelectorAll("[data-ob-step]").forEach((panel) => {
      panel.classList.toggle("hidden", Number(panel.getAttribute("data-ob-step")) !== n);
    });
    document.querySelectorAll("[data-ob-step-btn]").forEach((btn) => {
      const active = Number(btn.getAttribute("data-ob-step-btn")) === n;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });
    const backBtn = document.getElementById("obBackBtn");
    const nextBtn = document.getElementById("obNextBtn");
    const saveBtn = document.getElementById("obSaveBtn");
    if (backBtn) backBtn.classList.toggle("hidden", n === 1);
    if (nextBtn) nextBtn.classList.toggle("hidden", n === 3);
    if (saveBtn) saveBtn.classList.toggle("hidden", n !== 3);
  }

  function populateOnboardingForm(profile, engines) {
    const p = Object.assign({}, state.studioProfile, profile || {});
    const setVal = (id, val) => { const el = document.getElementById(id); if (el) el.value = String(val ?? ""); };
    setVal("obCreatorName", p.creator_name);
    setVal("obChannelName", p.channel_name);
    setVal("obGuardianLabel", p.guardian_label);
    setVal("obWorldName", p.world_name);
    setVal("obMcHost", p.mc_host);
    setVal("obJavaPort", p.mc_java_port);
    setVal("obBedrockPort", p.mc_bedrock_port);
    setVal("obSpawnCoords", p.spawn_coords);
    setVal("obRetentionDays", p.retention_days);
    const pills = document.getElementById("obEnginePills");
    if (pills) {
      pills.textContent = "";
      const e = engines || {};
      [
        ["Video Engine (ffmpeg)", Boolean(e.ffmpeg_ready)],
        ["Memory Hub", Boolean(e.memory_ready)],
        ["YouTube OAuth", Boolean(e.youtube_configured)],
      ].forEach(([lbl, ok]) => {
        const sp = document.createElement("span");
        sp.className = "status-pill " + (ok ? "status-teal" : "status-purple");
        sp.textContent = lbl + (ok ? ": Ready" : ": Optional");
        pills.appendChild(sp);
      });
    }
  }

  async function openOnboardingWizard() {
    const modal = document.getElementById("onboardingModal");
    if (!modal) return;
    const res = await api("/api/aux/onboarding/profile", { allow401: true });
    if (res.ok && res.data) {
      populateOnboardingForm(res.data.profile, res.data.engines);
    } else {
      populateOnboardingForm(state.studioProfile, {});
    }
    setOnboardingStep(1);
    modal.classList.remove("hidden");
  }

  async function refreshChallenge() {
    const res = await api("/api/aux/auth/challenge", { allow401: true });
    if (res.ok && res.data) {
      state.nonce = String(res.data.nonce || "");
      state.csrfToken = String(res.data.csrf_token || "");
      state.pinLength = Number(res.data.pin_length || 4);
      state.setupRequired = Boolean(res.data.setup_required);
      state.setupTokenRequired = res.data.setup_token_required !== false;
      state.setupStep = "create";
      state.setupFirstPin = "";
      syncGateSetupUi();
    }
  }

  async function submitPinUnlock() {
    if (state.unlockBusy) return;
    state.unlockBusy = true;
    setGateError("");
    if (state.gateOrb) {
      state.gateOrb.setPhase("thinking");
      state.gateOrb.impulse({ type: "spark" });
    }

    if (!state.nonce) {
      await refreshChallenge();
    }

    const pinAttempt = state.pinBuffer;
    if (state.setupRequired) {
      if (state.setupStep === "create") {
        state.setupFirstPin = pinAttempt;
        state.setupStep = "confirm";
        state.pinBuffer = "";
        state.unlockBusy = false;
        renderPinDots(false);
        syncGateSetupUi();
        return;
      }
      if (pinAttempt !== state.setupFirstPin) {
        state.setupFirstPin = "";
        state.setupStep = "create";
        state.pinBuffer = "";
        state.unlockBusy = false;
        renderPinDots(true);
        shakePinDots();
        setGateError("Those two PINs did not match. Pick a 4-digit PIN again.");
        syncGateSetupUi();
        return;
      }
    }

    const tokInput = document.getElementById("pinSetupTokenInput");
    const setupToken = tokInput ? String(tokInput.value || "").trim() : "";
    const res = await api(state.setupRequired ? "/api/aux/auth/bootstrap-pin" : "/api/aux/auth/unlock", {
      method: "POST",
      allow401: true,
      body: state.setupRequired
        ? {
            pin: state.setupFirstPin,
            confirm_pin: pinAttempt,
            nonce: state.nonce,
            csrf_token: state.csrfToken,
            setup_token: setupToken,
          }
        : {
            pin: pinAttempt,
            nonce: state.nonce,
            csrf_token: state.csrfToken,
          },
    });

    state.unlockBusy = false;

    if (res.ok && res.data && res.data.authenticated) {
      state.authenticated = true;
      state.sessionId = String(res.data.session_id || "");
      state.csrfToken = String(res.data.csrf_token || state.csrfToken || "");
      state.pinBuffer = "";
      state.setupRequired = false;
      state.setupFirstPin = "";
      state.setupStep = "create";
      try {
        window.sessionStorage.setItem("aux_has_session", "1");
      } catch (_err) {}
      renderPinDots(false);
      if (state.gateOrb) {
        state.gateOrb.setPhase("success");
        state.gateOrb.impulse({ type: "boom" });
      }
      await enterPortal(Boolean(res.data.onboarding_required));
      return;
    }

    state.pinBuffer = "";
    renderPinDots(true);
    shakePinDots();
    if (state.gateOrb) {
      state.gateOrb.setPhase("blocked");
      state.gateOrb.impulse({ type: "flinch" });
    }

    if (res.status === 429 && res.data) {
      const secs = Number(res.data.retry_after_secs || 60);
      setGateError(res.data.message || "Too many tries! Wait " + secs + " seconds and try again.");
    } else if (res.data && res.data.message) {
      const left = typeof res.data.attempts_remaining === "number"
        ? " (" + res.data.attempts_remaining + " tries left)"
        : "";
      if (res.data.error === "setup_token_required") {
        const tokWrap = document.getElementById("pinSetupTokenWrap");
        if (tokWrap) tokWrap.classList.remove("hidden");
      }
      setGateError(res.data.message + left);
    } else {
      setGateError("Oops, that PIN did not match. Try again!");
    }

    await refreshChallenge();
  }

  function handlePinDigit(digit) {
    if (state.authenticated || state.unlockBusy) return;
    if (state.pinBuffer.length >= state.pinLength) return;
    state.pinBuffer += String(digit);
    setGateError("");
    renderPinDots(false);
    if (state.gateOrb) {
      state.gateOrb.setAwakeTarget(0.24 + state.pinBuffer.length * 0.1);
      state.gateOrb.impulse({ type: "spark" });
    }
    if (state.pinBuffer.length === state.pinLength) {
      submitPinUnlock();
    }
  }

  function handlePinAction(action) {
    if (state.authenticated || state.unlockBusy) return;
    if (action === "clear") {
      state.pinBuffer = "";
      setGateError("");
      renderPinDots(false);
    } else if (action === "back") {
      state.pinBuffer = state.pinBuffer.slice(0, -1);
      renderPinDots(false);
    }
  }

  const YT_OAUTH_TOASTS = {
    connected: { msg: "YouTube connected! You can now upload Private videos right from AUX!", tone: "success" },
    session_expired: { msg: "Your AUX PIN session timed out during sign-in. Tap Connect YouTube to try again!", tone: "warn" },
    error_state: { msg: "YouTube sign-in expired or did not match this session. Tap Connect YouTube again!", tone: "warn" },
    error_denied: { msg: "YouTube sign-in was canceled. You can connect anytime!", tone: "info" },
    error_exchange: { msg: "YouTube did not finish connecting right now. Ask Admin to check the setup or try again!", tone: "warn" },
  };

  function readBootQueryParams() {
    try {
      const qs = new URLSearchParams(window.location.search || "");
      return {
        tab: String(qs.get("tab") || "").trim().toLowerCase(),
        ytOauth: String(qs.get("yt_oauth") || "").trim().toLowerCase(),
      };
    } catch (_err) {
      return { tab: "", ytOauth: "" };
    }
  }

  function clearBootQueryParams() {
    try {
      if (window.location.search && window.history && typeof window.history.replaceState === "function") {
        window.history.replaceState(null, "", "/");
      }
    } catch (_err) {}
  }

  function consumeBootQueryParams() {
    const params = readBootQueryParams();
    if (!params.tab && !params.ytOauth) return;
    const validTabs = ["ask", "studio", "vault", "youtube", "world"];
    if (params.tab && validTabs.indexOf(params.tab) !== -1) {
      setTab(params.tab);
    }
    if (params.ytOauth && YT_OAUTH_TOASTS[params.ytOauth]) {
      const entry = YT_OAUTH_TOASTS[params.ytOauth];
      toast(entry.msg, entry.tone);
    }
    clearBootQueryParams();
  }

  function lockToGate(reason) {
    pauseAllAudio(null);
    state.authenticated = false;
    state.sessionId = "";
    state.pinBuffer = "";
    try {
      window.sessionStorage.removeItem("aux_has_session");
    } catch (_err) {}
    renderPinDots(false);
    setGateError(reason || "");

    const gate = document.getElementById("gate");
    const portal = document.getElementById("portal");
    if (portal) {
      portal.classList.add("hidden");
      portal.setAttribute("aria-hidden", "true");
    }
    if (gate) {
      gate.classList.remove("hidden");
    }
    if (state.gateOrb) {
      state.gateOrb.setPhase("idle");
    }
    if (modules.clips && modules.clips.onLock) modules.clips.onLock();
    if (modules.youtube && modules.youtube.onLock) modules.youtube.onLock();
    refreshChallenge();
  }

  async function enterPortal(onboardingRequired) {
    const gate = document.getElementById("gate");
    const portal = document.getElementById("portal");
    if (gate) gate.classList.add("hidden");
    if (portal) {
      portal.classList.remove("hidden");
      portal.setAttribute("aria-hidden", "false");
    }

    initAgentOrb();
    orbAction("success", "burst", "Ready to create");

    const sessRes = await api("/api/aux/session");
    if (sessRes.ok && sessRes.data) {
      if (sessRes.data.session_id) state.sessionId = String(sessRes.data.session_id);
      if (sessRes.data.csrf_token) state.csrfToken = String(sessRes.data.csrf_token);
      state.transcript = sliceTranscriptAfterCleared(sessRes.data.transcript);
      if (sessRes.data.profile) {
        applyStudioProfile(sessRes.data.profile);
      }
      if (sessRes.data.status) {
        updateEngineBadge(sessRes.data.status);
      }
      renderChatFeed();
      if (onboardingRequired || sessRes.data.onboarding_required) {
        await openOnboardingWizard();
      }
    }

    refreshEngineStatus();
    if (modules.studio && modules.studio.onUnlock) modules.studio.onUnlock();
    if (modules.youtube && modules.youtube.onUnlock) modules.youtube.onUnlock();
    if (modules.clips && modules.clips.onUnlock) modules.clips.onUnlock();
    if (modules.world && modules.world.onUnlock) modules.world.onUnlock();
    consumeBootQueryParams();
  }

  function initGateOrb() {
    if (state.gateOrb || typeof window.createAuxPresence !== "function") return;
    const canvas = document.getElementById("orb");
    const wrap = document.getElementById("orbWrap");
    if (!canvas || !wrap) return;
    state.gateOrb = window.createAuxPresence(canvas, wrap);
    wrap.addEventListener("click", () => {
      const types = ["spark", "burst", "whirl", "boom"];
      state.gateOrb.impulse({ type: types[state.orbTapCount % types.length] });
      state.orbTapCount += 1;
    });
  }

  function initAgentOrb() {
    if (state.agentOrb || typeof window.createAuxPresence !== "function") return;
    const canvas = document.getElementById("agentOrb");
    const wrap = document.getElementById("agentOrbWrap");
    if (!canvas || !wrap) return;
    state.agentOrb = window.createAuxPresence(canvas, wrap);
    wrap.addEventListener("click", () => {
      const types = ["spark", "burst", "whirl", "boom"];
      state.agentOrb.setPhase("success");
      state.agentOrb.impulse({ type: types[state.orbTapCount % types.length] });
      const line = document.getElementById("agentHeroLine");
      if (line) {
        line.textContent = HIGH_FIVE_LINES[state.orbTapCount % HIGH_FIVE_LINES.length];
      }
      state.orbTapCount += 1;
    });
  }

  /* ========================
     5-TAB NAVIGATION
     ======================== */
  function setTab(tabId) {
    const valid = ["ask", "studio", "clips", "vault", "youtube", "world"];
    const prev = state.activeTab;
    const next = valid.indexOf(tabId) !== -1 ? tabId : "ask";
    state.activeTab = next;

    if (prev === "clips" && next !== "clips" && modules.clips && modules.clips.onClose) {
      modules.clips.onClose();
    }

    document.querySelectorAll(".tab-panel").forEach((panel) => {
      panel.classList.toggle("is-active", panel.getAttribute("data-panel") === next);
    });
    document.querySelectorAll("[data-tab]").forEach((btn) => {
      const active = btn.getAttribute("data-tab") === next;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-current", active ? "page" : "false");
    });

    if (next === "clips" && modules.clips && modules.clips.openClipStudio) {
      modules.clips.openClipStudio({ skipTabSwitch: true });
    } else if (next === "vault" && modules.studio && modules.studio.loadVault) {
      modules.studio.loadVault();
    } else if (next === "youtube" && modules.youtube) {
      if (modules.youtube.loadProjects) modules.youtube.loadProjects();
      if (modules.youtube.loadContinuity) modules.youtube.loadContinuity();
    } else if (next === "world" && modules.world && modules.world.refreshAll) {
      modules.world.refreshAll();
    }
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  /* ========================
     TAB 1: ASK AUX CHAT
     ======================== */
  function renderStarterChips() {
    const bar = document.getElementById("starterBar");
    if (!bar) return;
    bar.textContent = "";
    STARTER_PROMPTS.forEach((promptText) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "chip-btn starter-chip-lg";
      btn.setAttribute("data-starter", promptText);
      btn.textContent = promptText;
      bar.appendChild(btn);
    });
  }

  const CHAT_CLEARED_ID_KEY = "aux_chat_cleared_after_id";
  const CHAT_CLEARED_TS_KEY = "aux_chat_cleared_after_ts";
  let chatResetSeq = 0;
  let newChatArmed = false;
  let newChatArmTimer = 0;
  let lastNewChatRepeatAt = 0;
  let lastHydratedTranscriptId = "";

  function readLocalMeta(key) {
    try {
      return window.localStorage.getItem(key) || "";
    } catch (_err) {
      return "";
    }
  }

  function writeLocalMeta(key, val) {
    try {
      if (val) {
        window.localStorage.setItem(key, String(val));
      } else {
        window.localStorage.removeItem(key);
      }
    } catch (_err) {}
  }

  function sliceTranscriptAfterCleared(rawList) {
    const list = Array.isArray(rawList) ? rawList : [];
    for (let i = list.length - 1; i >= 0; i -= 1) {
      if (list[i] && list[i].id != null && String(list[i].id).trim()) {
        lastHydratedTranscriptId = String(list[i].id);
        break;
      }
    }
    const clearedId = readLocalMeta(CHAT_CLEARED_ID_KEY);
    const clearedTs = readLocalMeta(CHAT_CLEARED_TS_KEY);
    let out = list;

    if (clearedId) {
      const idx = out.findIndex((e) => e && e.id != null && String(e.id) === clearedId);
      if (idx !== -1) {
        out = out.slice(idx + 1);
      } else if (/^\d+$/.test(clearedId)) {
        const clearedNum = Number(clearedId);
        out = out.filter((e) => !(e && e.id != null && /^\d+$/.test(String(e.id)) && Number(e.id) <= clearedNum));
      }
    }
    if (clearedTs) {
      const cutMs = Date.parse(clearedTs);
      if (Number.isFinite(cutMs)) {
        out = out.filter((e) => {
          if (!e || !e.created_at) return true;
          const t = Date.parse(String(e.created_at));
          return !Number.isFinite(t) || t > cutMs;
        });
      }
    }
    return out;
  }

  function disarmNewChatBtn() {
    newChatArmed = false;
    if (newChatArmTimer) {
      window.clearTimeout(newChatArmTimer);
      newChatArmTimer = 0;
    }
    syncNewChatBtn();
  }

  function syncNewChatBtn() {
    const btn = document.getElementById("newChatBtn");
    if (!btn) return;
    const hasMessages = Array.isArray(state.transcript) && state.transcript.length > 0;
    btn.classList.toggle("hidden", !hasMessages && !newChatArmed);
    btn.classList.toggle("is-armed", newChatArmed);
    btn.textContent = newChatArmed ? "Tap Again to Start Fresh" : "New Chat";
    btn.setAttribute("aria-pressed", newChatArmed ? "true" : "false");
  }

  function handleNewChatTrigger() {
    if (!state.transcript.length && !newChatArmed) return;
    if (!newChatArmed) {
      newChatArmed = true;
      if (newChatArmTimer) window.clearTimeout(newChatArmTimer);
      newChatArmTimer = window.setTimeout(() => {
        disarmNewChatBtn();
      }, 4500);
      syncNewChatBtn();
      toast("Tap again to start a fresh chat (AUX keeps all your Brain memories!).", "info");
      return;
    }

    // Confirmed 2nd tap: pure UI reset preserving #chatInput draft & 0 DB/Thaladex deletes!
    disarmNewChatBtn();
    chatResetSeq += 1;

    let latestId = lastHydratedTranscriptId;
    let hasUnsavedLiveMsg = false;
    for (let i = state.transcript.length - 1; i >= 0; i -= 1) {
      const item = state.transcript[i];
      if (item && item.id != null && String(item.id).trim()) {
        latestId = String(item.id);
        break;
      }
      hasUnsavedLiveMsg = true;
    }
    if (latestId) {
      writeLocalMeta(CHAT_CLEARED_ID_KEY, latestId);
    }
    if (hasUnsavedLiveMsg) {
      writeLocalMeta(CHAT_CLEARED_TS_KEY, new Date().toISOString());
    } else {
      writeLocalMeta(CHAT_CLEARED_TS_KEY, "");
    }

    state.transcript = [];
    state.chatBusy = false;
    const sendBtn = document.getElementById("chatSendBtn");
    if (sendBtn) sendBtn.disabled = false;

    renderChatFeed();
    orbAction("idle", "spark", "Ready to create");
    toast("Fresh chat ready! Your Memory Brain is still safe.", "success");
  }

  function renderChatFeed() {
    const feed = document.getElementById("chatFeed");
    syncNewChatBtn();
    if (!feed) return;

    if (!state.transcript.length) {
      feed.classList.add("is-empty");
      feed.textContent = "";
      const note = document.createElement("p");
      note.className = "helper-note chat-empty-hint";
      note.textContent = "Tap a starter idea above to put it in the message box, or type your own question below!";
      feed.appendChild(note);
      return;
    }

    feed.classList.remove("is-empty");

    const html = state.transcript.map((entry, idx) => {
      const isUser = entry.role === "user";
      const cls = isUser
        ? "chat-msg chat-msg-user"
        : "chat-msg chat-msg-aux" + (entry.blocked ? " is-blocked" : "");
      const speaker = isUser ? "You" : "AUX";

      let memoriesHtml = "";
      if (Array.isArray(entry.saved_memories) && entry.saved_memories.length) {
        memoriesHtml =
          '<div class="saved-memory-strip">' +
          entry.saved_memories.map((m) => {
            const lName = LAYER_LABELS[m.layer] || m.layer || "Memory";
            return '<span class="status-pill status-teal">Saved to ' + esc(lName) + ": " + esc(m.statement) + "</span>";
          }).join("") +
          "</div>";
      }

      let cardsHtml = "";
      if (Array.isArray(entry.action_cards) && entry.action_cards.length) {
        cardsHtml =
          '<div class="action-cards-row">' +
          entry.action_cards.map((card, cIdx) => {
            const label = card.label || "Try This";
            const summary = card.summary || "";
            const done = Boolean(card._done);
            return (
              '<div class="action-card">' +
              '<div class="action-card-title">' + esc(label) + "</div>" +
              (summary ? '<p class="action-card-summary">' + esc(summary) + "</p>" : "") +
              '<button type="button" class="btn ' + (done ? "btn-ghost" : "btn-teal") + ' btn-sm" data-card-msg="' + idx + '" data-card-idx="' + cIdx + '"' + (done ? " disabled" : "") + ">" +
              esc(done ? "Saved to Brain!" : actionCardVerb(card.type)) +
              "</button>" +
              "</div>"
            );
          }).join("") +
          "</div>";
      }

      return (
        '<article class="' + cls + '">' +
        '<span class="chat-meta">' + esc(speaker) + "</span>" +
        '<div class="chat-bubble">' + esc(entry.text || "") + "</div>" +
        memoriesHtml +
        cardsHtml +
        "</article>"
      );
    }).join("");

    feed.innerHTML = html;

    // R17-A: Mount "Make it simpler" chip under the latest AUX reply (pure DOM textContent)
    let lastAuxIdx = -1;
    for (let i = state.transcript.length - 1; i >= 0; i -= 1) {
      if (state.transcript[i] && state.transcript[i].role !== "user") {
        lastAuxIdx = i;
        break;
      }
    }
    if (lastAuxIdx >= 0) {
      const articles = feed.querySelectorAll(".chat-msg");
      const targetArticle = articles[lastAuxIdx];
      if (targetArticle) {
        const chipRow = document.createElement("div");
        chipRow.className = "simpler-chip-row";
        const simplerBtn = document.createElement("button");
        simplerBtn.type = "button";
        simplerBtn.className = "chip-btn starter-chip-lg";
        simplerBtn.setAttribute("data-simpler-chip", "1");
        simplerBtn.textContent = "Make it simpler";
        chipRow.appendChild(simplerBtn);
        targetArticle.appendChild(chipRow);
      }
    }
  }

  function actionCardVerb(type) {
    if (type === "produce_song") return "Open in Song Lab";
    if (type === "make_thumbnail") return "Open Thumbnail Maker";
    if (type === "save_memory") return "Save to Brain";
    if (type === "youtube_plan") return "Plan This Video";
    if (type === "mycraft_quest") return "Roll MyCraft Idea";
    if (type === "check_worlds") return "Check MyCraft";
    return "Go";
  }

  async function runActionCard(msgIdx, cardIdx) {
    const msg = state.transcript[msgIdx];
    if (!msg || !Array.isArray(msg.action_cards)) return;
    const card = msg.action_cards[cardIdx];
    if (!card) return;
    const payload = card.payload || {};

    if (card.type === "produce_song") {
      setTab("studio");
      if (modules.studio && modules.studio.prefillComposer) {
        modules.studio.prefillComposer(payload);
      }
      toast("Loaded into Song Lab! Tap Make It when ready!", "success");
      return;
    }

    if (card.type === "make_thumbnail") {
      setTab("youtube");
      if (modules.youtube && modules.youtube.prefillThumbnail) {
        modules.youtube.prefillThumbnail(payload);
      }
      toast("Loaded into Thumbnail Maker!", "success");
      return;
    }

    if (card.type === "save_memory") {
      const layer = payload.layer || "ideas_and_goals";
      const statement = payload.statement || "";
      if (!statement) return;
      const res = await api("/api/aux/memory", {
        method: "POST",
        body: { layer, statement },
      });
      if (res.ok) {
        card._done = true;
        renderChatFeed();
        orbAction("success", "spark", "Remembered!");
        toast("Saved to AUX's Memory Brain!", "success");
        if (modules.world && modules.world.loadMemory) {
          modules.world.loadMemory();
        }
      } else {
        toast("Could not save that memory right now.", "error");
      }
      return;
    }

    if (card.type === "youtube_plan") {
      setTab("youtube");
      if (modules.youtube && modules.youtube.openAndPlan) {
        modules.youtube.openAndPlan(payload);
      }
      return;
    }

    if (card.type === "mycraft_quest") {
      setTab("world");
      if (modules.world && modules.world.rollQuestFromCard) {
        modules.world.rollQuestFromCard(payload);
      }
      return;
    }

    if (card.type === "check_worlds") {
      setTab("world");
      if (modules.world && modules.world.loadWorlds) {
        modules.world.loadWorlds();
      }
    }
  }

  async function sendChatMessage(rawText) {
    const text = String(rawText || "").trim();
    if (!text || state.chatBusy) return;

    disarmNewChatBtn();
    const myResetSeq = chatResetSeq;
    state.chatBusy = true;
    const input = document.getElementById("chatInput");
    const btn = document.getElementById("chatSendBtn");
    if (input) input.value = "";
    if (btn) btn.disabled = true;

    state.transcript.push({ role: "user", text });
    renderChatFeed();
    orbAction("thinking", "spark", "Thinking...");

    const res = await api("/api/aux/chat", {
      method: "POST",
      body: { message: text },
    });

    // R27-D: Drop stale in-flight reply if Creator confirmed New Chat while waiting!
    if (myResetSeq !== chatResetSeq) {
      return;
    }

    state.chatBusy = false;
    if (btn) btn.disabled = false;

    if (res.ok && res.data) {
      const replyText = res.data.reply || res.data.message || "Got it!";
      const saved = Array.isArray(res.data.saved_memories) ? res.data.saved_memories : [];
      const cards = Array.isArray(res.data.action_cards) ? res.data.action_cards : [];
      const blocked = Boolean(res.data.blocked);
      const replyId = res.data.id != null ? String(res.data.id) : "";

      const msgObj = {
        role: "assistant",
        text: replyText,
        saved_memories: saved,
        action_cards: cards,
        blocked,
      };
      if (replyId) msgObj.id = replyId;
      state.transcript.push(msgObj);
      renderChatFeed();

      if (blocked) {
        orbAction("blocked", "flinch", "Let's keep it friendly");
      } else {
        orbAction("success", cards.length ? "burst" : "spark", "Ready to create");
      }
      if (res.data.source && ENGINE_LABELS[String(res.data.source).toLowerCase()]) {
        updateEngineBadge({ brain_engine: res.data.source });
      }

      if (saved.length && modules.world && modules.world.loadMemory) {
        modules.world.loadMemory();
      }
    } else {
      state.transcript.push({
        role: "assistant",
        text: "Hmm, AUX hit a quick bump connecting. Try sending that again!",
      });
      renderChatFeed();
      orbAction("idle", "flinch", "Ready to create");
    }

    const feed = document.getElementById("chatFeed");
    if (feed && feed.lastElementChild) {
      feed.lastElementChild.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  }

  function bindGlobalEvents() {
    // Keypad clicks
    const keypad = document.getElementById("keypad");
    if (keypad) {
      keypad.addEventListener("click", (e) => {
        const btn = e.target.closest("button");
        if (!btn) return;
        const digit = btn.getAttribute("data-key");
        const action = btn.getAttribute("data-action");
        if (digit !== null) handlePinDigit(digit);
        else if (action) handlePinAction(action);
      });
    }

    // Physical keyboard PIN input
    document.addEventListener("keydown", (e) => {
      if (state.authenticated) {
        if (e.key === "Escape") closeLightbox();
        return;
      }
      if (/^[0-9]$/.test(e.key)) {
        e.preventDefault();
        handlePinDigit(e.key);
      } else if (e.key === "Backspace") {
        e.preventDefault();
        handlePinAction("back");
      } else if (e.key === "Escape") {
        e.preventDefault();
        handlePinAction("clear");
      }
    });

    // Tab navigation (both desktop topbar and mobile bottom bar)
    document.querySelectorAll("[data-tab]").forEach((btn) => {
      btn.addEventListener("click", () => {
        setTab(btn.getAttribute("data-tab"));
      });
    });

    // 1-tap Video Editor jump buttons from Vault & YouTube (and back to YouTube)
    const vaultUploadClipBtn = document.getElementById("vaultUploadClipBtn");
    if (vaultUploadClipBtn) {
      vaultUploadClipBtn.addEventListener("click", () => setTab("clips"));
    }
    const ytUploadClipBtn = document.getElementById("ytUploadClipBtn");
    if (ytUploadClipBtn) {
      ytUploadClipBtn.addEventListener("click", () => setTab("clips"));
    }
    const clipsJumpYoutubeBtn = document.getElementById("clipsJumpYoutubeBtn");
    if (clipsJumpYoutubeBtn) {
      clipsJumpYoutubeBtn.addEventListener("click", () => setTab("youtube"));
    }

    // R19-C: Global delegation for "Download All My Stuff (.zip)" backup buttons
    document.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-aux-takeout]");
      if (btn) downloadAllMyStuff(btn);
    });

    // Lock button
    const lockBtn = document.getElementById("lockBtn");
    if (lockBtn) {
      lockBtn.addEventListener("click", async () => {
        await api("/api/aux/auth/lock", { method: "POST", allow401: true });
        lockToGate("");
        toast("AUX is locked!", "info");
      });
    }

    // Topbar Setup button reopens 3-step onboarding wizard anytime
    const setupBtn = document.getElementById("openStudioSetupBtn");
    if (setupBtn) {
      setupBtn.addEventListener("click", () => openOnboardingWizard());
    }
    document.querySelectorAll("[data-ob-step-btn]").forEach((btn) => {
      btn.addEventListener("click", () => setOnboardingStep(btn.getAttribute("data-ob-step-btn")));
    });
    const obBackBtn = document.getElementById("obBackBtn");
    if (obBackBtn) {
      obBackBtn.addEventListener("click", () => setOnboardingStep(state.onboardingStep - 1));
    }
    const obNextBtn = document.getElementById("obNextBtn");
    if (obNextBtn) {
      obNextBtn.addEventListener("click", () => setOnboardingStep(state.onboardingStep + 1));
    }
    const obForm = document.getElementById("onboardingForm");
    if (obForm) {
      obForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const getVal = (id) => { const el = document.getElementById(id); return el ? el.value : ""; };
        const res = await api("/api/aux/onboarding/profile", {
          method: "POST",
          body: {
            creator_name: getVal("obCreatorName"),
            channel_name: getVal("obChannelName"),
            guardian_label: getVal("obGuardianLabel"),
            world_name: getVal("obWorldName"),
            mc_host: getVal("obMcHost"),
            mc_java_port: Number(getVal("obJavaPort") || 25565),
            mc_bedrock_port: Number(getVal("obBedrockPort") || 19132),
            spawn_coords: getVal("obSpawnCoords"),
            retention_days: Number(getVal("obRetentionDays") || 10),
          },
        });
        if (res.ok && res.data && res.data.profile) {
          applyStudioProfile(res.data.profile);
          const modal = document.getElementById("onboardingModal");
          if (modal) modal.classList.add("hidden");
          orbAction("success", "boom", "Studio ready!");
          toast("Studio profile saved!", "success");
        } else {
          toast("Could not save setup right now. Try again!", "warn");
        }
      });
    }
    // Skip onboarding button
    const ackBtn = document.getElementById("onboardingAckBtn");
    if (ackBtn) {
      ackBtn.addEventListener("click", async () => {
        await api("/api/aux/onboarding/ack", {
          method: "POST",
          body: { version: "2.0", outcome: "skipped" },
        });
        const modal = document.getElementById("onboardingModal");
        if (modal) modal.classList.add("hidden");
        orbAction("success", "boom", "Let's create!");
      });
    }

    // Lightbox close
    const lbClose = document.getElementById("lightboxCloseBtn");
    const lbModal = document.getElementById("lightboxModal");
    if (lbClose) lbClose.addEventListener("click", closeLightbox);
    if (lbModal) {
      lbModal.addEventListener("click", (e) => {
        if (e.target === lbModal) closeLightbox();
      });
    }

    // R27-D: Safe 2-Tap New Chat reset (ignores key-repeat, preserves #chatInput draft, 0 DB/Thaladex deletes)
    const newChatBtn = document.getElementById("newChatBtn");
    if (newChatBtn) {
      newChatBtn.addEventListener("keydown", (e) => {
        if ((e.key === "Enter" || e.key === " ") && e.repeat) {
          lastNewChatRepeatAt = Date.now();
          e.preventDefault();
          e.stopPropagation();
        }
      });
      newChatBtn.addEventListener("click", (e) => {
        if (e.repeat || (Date.now() - lastNewChatRepeatAt < 100)) {
          e.preventDefault();
          return;
        }
        handleNewChatTrigger();
      });
    }

    // Ask AUX form
    const chatForm = document.getElementById("chatForm");
    if (chatForm) {
      chatForm.addEventListener("submit", (e) => {
        e.preventDefault();
        const input = document.getElementById("chatInput");
        if (input) sendChatMessage(input.value);
      });
    }

    // Starter chips & action cards delegation
    renderStarterChips();
    const askPanel = document.getElementById("tab-ask");
    if (askPanel) {
      askPanel.addEventListener("click", (e) => {
        const simpler = e.target.closest("[data-simpler-chip]");
        if (simpler) {
          const input = document.getElementById("chatInput");
          if (!input) return;
          if (String(input.value || "").trim()) {
            toast("Finish or clear your draft first before inserting a quick prompt!", "info");
            input.focus();
            return;
          }
          const prompt = "Can you explain that again in simpler, shorter words?";
          input.value = prompt;
          input.focus();
          if (typeof input.setSelectionRange === "function") {
            input.setSelectionRange(prompt.length, prompt.length);
          }
          return;
        }
        const starter = e.target.closest("[data-starter]");
        if (starter) {
          // R16-A: Fill #chatInput and focus it (do NOT auto-send so Creator can edit first!)
          const txt = starter.getAttribute("data-starter") || "";
          const input = document.getElementById("chatInput");
          if (input) {
            input.value = txt;
            input.focus();
            if (typeof input.setSelectionRange === "function") {
              input.setSelectionRange(txt.length, txt.length);
            }
          }
          return;
        }
        const cardBtn = e.target.closest("[data-card-msg]");
        if (cardBtn) {
          const mIdx = Number(cardBtn.getAttribute("data-card-msg"));
          const cIdx = Number(cardBtn.getAttribute("data-card-idx"));
          runActionCard(mIdx, cIdx);
        }
      });
    }
  }

  function registerServiceWorker() {
    if (!("serviceWorker" in navigator)) return;
    if (window.location.protocol !== "https:" && window.location.hostname !== "127.0.0.1" && window.location.hostname !== "localhost") {
      return;
    }
    navigator.serviceWorker.register("./sw.js").catch(() => {});
  }

  async function boot() {
    initGateOrb();
    bindGlobalEvents();
    Object.keys(modules).forEach((k) => {
      if (modules[k] && typeof modules[k].init === "function") {
        modules[k].init();
      }
    });
    registerServiceWorker();

    // Only probe /api/aux/session on boot if this tab previously unlocked or returned from OAuth callback
    let hadSession = false;
    try {
      hadSession = window.sessionStorage.getItem("aux_has_session") === "1";
    } catch (_err) {
      hadSession = false;
    }
    const bootParams = readBootQueryParams();
    if (hadSession || Boolean(bootParams.ytOauth)) {
      const existing = await api("/api/aux/session", { allow401: true });
      if (existing.ok && existing.data && existing.data.authenticated) {
        state.authenticated = true;
        state.sessionId = String(existing.data.session_id || "");
        state.csrfToken = String(existing.data.csrf_token || "");
        await enterPortal(Boolean(existing.data.onboarding_required));
        return;
      }
      try {
        window.sessionStorage.removeItem("aux_has_session");
      } catch (_err) {}
    }

    if (bootParams.ytOauth && YT_OAUTH_TOASTS[bootParams.ytOauth]) {
      setGateError(YT_OAUTH_TOASTS[bootParams.ytOauth].msg);
      clearBootQueryParams();
    }

    await refreshChallenge();
  }

  window.AuxApp = {
    state,
    modules,
    LAYER_LABELS,
    esc,
    safeUrl,
    toast,
    isVaultItemActive,
    sortPinnedFirst,
    applyStudioProfile,
    openOnboardingWizard,
    orbAction,
    updateEngineBadge,
    api,
    attachMediaFallback,
    triggerDownload,
    downloadAllMyStuff,
    registerAudio,
    pauseAllAudio,
    setTab,
    openLightbox,
    renderChatFeed,
    sendChatMessage,
    sliceTranscriptAfterCleared,
    handleNewChatTrigger,
    syncProjectSelects() {
      const selects = document.querySelectorAll("#studioProjectSelect, #thumbProjectSelect");
      selects.forEach((sel) => {
        const current = sel.value;
        const opts = ['<option value="">Not linked yet</option>'].concat(
          state.projects.map((p) => '<option value="' + esc(p.id) + '">' + esc(p.title) + "</option>")
        );
        sel.innerHTML = opts.join("");
        if (current) sel.value = current;
      });
    },
  };

  document.addEventListener("DOMContentLoaded", boot);
})();
