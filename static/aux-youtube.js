/* AUX v2.0 YouTube Studio Planner + 16:9 Thumbnail Maker + Video Kit Download */
(() => {
  "use strict";

  const App = window.AuxApp;
  if (!App) return;

  const STAMP_COLORS = {
    teal: { fill: "#73E7D3", glow: "rgba(115, 231, 211, 0.72)", pill: "rgba(16, 12, 32, 0.78)" },
    gold: { fill: "#FFD39A", glow: "rgba(255, 211, 154, 0.72)", pill: "rgba(16, 12, 32, 0.78)" },
    violet: { fill: "#D2BCFF", glow: "rgba(168, 131, 255, 0.78)", pill: "rgba(16, 12, 32, 0.78)" },
  };

  const ytState = {
    thumbStyle: "Epic Gaming",
    thumbPollTimer: 0,
    vizMode: "bars",
    vizAspect: "16:9",
    vizPollTimer: 0,
    stampLayout: "bottom_left_safe",
    stampColor: "teal",
    stampShowGuide: true,
    stampLoadedId: "",
    stampImage: null,
    abActiveSlot: "A",
    deleteArmedId: "",
    deleteArmTimer: 0,
    lastPlans: {},
    lastCitedFacts: {},
    dropKits: {},
    chaptersOpen: {},
    chapterDrafts: {},
    descOpen: {},
    descDrafts: {},
    projectDetailsOpen: {},
    feedPreviewOpen: {},
    feedPreviewMode: {},
    activeYtTool: "",
    continuityFacts: [],
    excludedFactIds: new Set(),
    oauth: {
      loaded: false,
      configured: false,
      connected: false,
      allow_public: false,
      channel_title: null,
      channel_handle: null,
      last_upload: null,
      setupOpen: false,
      disconnectArmed: false,
      disconnectTimer: 0,
      busy: false,
      uploadOpen: {},
      uploadBusy: {},
      uploadResult: {},
      uploadDraft: {},
    },
  };

  const VIZ_STAGE_COPY = {
    QUEUED: "Setting up the video renderer...",
    WAKING_GPU: "Getting the video studio ready...",
    GENERATING: "Rendering your glowing visualizer...",
    MASTERING: "Polishing video and audio...",
    READY: "Music video ready!",
    FAILED: "Video studio hit a bump",
  };

  const STAGES = [
    { id: "idea", label: "Idea" },
    { id: "filming", label: "Filming" },
    { id: "ready", label: "Ready" },
    { id: "posted", label: "Posted" },
  ];

  const THUMB_STAGE_COPY = {
    QUEUED: "Getting the art easel ready...",
    WAKING_GPU: "Starting studio computer...",
    GENERATING: "Painting your 16:9 thumbnail...",
    MASTERING: "Finishing colors...",
    READY: "Thumbnail ready!",
    FAILED: "Could not paint thumbnail",
  };

  function selectThumbStyle(style) {
    ytState.thumbStyle = style || "Epic Gaming";
    document.querySelectorAll("#thumbStylePills .style-pill").forEach((pill) => {
      pill.classList.toggle("is-selected", pill.getAttribute("data-style") === ytState.thumbStyle);
    });
  }

  const YT_TOOL_TITLES = {
    newVideoForm: "Start a New Video Idea",
    thumbMakerCard: "16:9 Thumbnail Maker",
    thumbStampCard: "Thumbnail Text Stamp",
    thumbAbCard: "Thumbnail Mobile-Feed A/B Preview",
    visualizerCard: "Music Video & Shorts Maker",
    ytContinuityCard: "Remembered From Past Episodes",
  };

  function cleanupVisualizerPlayback() {
    const vizCard = document.getElementById("visualizerCard");
    if (!vizCard) return;
    vizCard.querySelectorAll("video").forEach((v) => {
      try { v.pause(); } catch (_err) {}
      const src = String(v.currentSrc || v.src || "");
      if (src.indexOf("blob:") === 0) {
        try { URL.revokeObjectURL(src); } catch (_err) {}
      }
    });
  }

  function closeYtTool() {
    if (ytState.activeYtTool === "visualizerCard") {
      cleanupVisualizerPlayback();
    }
    ytState.activeYtTool = "";
    syncYtToolsUi();
  }

  function openYtTool(toolId, opts) {
    const options = opts || {};
    if (toolId === "clipStudioCard") {
      closeYtTool();
      if (App.setTab) App.setTab("clips");
      return;
    }
    if (!toolId || !YT_TOOL_TITLES[toolId]) {
      closeYtTool();
      return;
    }
    if (ytState.activeYtTool === "visualizerCard" && toolId !== "visualizerCard") {
      cleanupVisualizerPlayback();
    }
    if (ytState.activeYtTool === toolId && !options.forceOpen) {
      closeYtTool();
      return;
    }
    ytState.activeYtTool = toolId;
    syncYtToolsUi();
    if (toolId === "thumbStampCard") {
      loadStampCoverImage();
      drawStampCanvas();
    } else if (toolId === "thumbAbCard") {
      renderAbPreview();
    } else if (toolId === "visualizerCard") {
      syncVisualizerSelects();
      updateVizPreviewFrame();
    }
  }

  function syncYtToolsUi() {
    const activeId = ytState.activeYtTool || "";
    const bar = document.getElementById("ytActiveToolBar");
    const lbl = document.getElementById("ytActiveToolLabel");
    if (bar) bar.classList.toggle("hidden", !activeId);
    if (lbl) lbl.textContent = YT_TOOL_TITLES[activeId] || "YouTube Tool";

    document.querySelectorAll("[data-yt-tool]").forEach((btn) => {
      const tid = btn.getAttribute("data-yt-tool") || "";
      const isOpen = tid === activeId;
      btn.classList.toggle("is-active", isOpen);
      btn.setAttribute("aria-expanded", isOpen ? "true" : "false");
    });

    Object.keys(YT_TOOL_TITLES).forEach((tid) => {
      const panel = document.getElementById(tid);
      if (panel) panel.classList.toggle("hidden", tid !== activeId);
    });
  }

  function hasSelectOption(sel, val) {
    if (!sel || !val) return false;
    return Array.from(sel.options).some((opt) => opt.value === val);
  }

  function flashGuidedFocus(el) {
    if (!el || !el.classList) return;
    el.classList.remove("is-guided-focus");
    void el.offsetWidth;
    el.classList.add("is-guided-focus");
    window.setTimeout(() => {
      el.classList.remove("is-guided-focus");
    }, 1600);
  }

  function prefillThumbnail(payload) {
    const p = payload || {};
    openYtTool("thumbMakerCard", { forceOpen: true });
    const promptEl = document.getElementById("thumbPrompt");
    const titleEl = document.getElementById("thumbTitle");
    const projEl = document.getElementById("thumbProjectSelect");
    if (promptEl && p.prompt) promptEl.value = p.prompt;
    if (titleEl && p.title) titleEl.value = p.title;
    if (projEl && p.project_id && hasSelectOption(projEl, p.project_id)) {
      projEl.value = p.project_id;
    }
    const card = document.getElementById("thumbMakerCard");
    if (card) {
      card.scrollIntoView({ behavior: "smooth", block: "start" });
      flashGuidedFocus(card);
    }
    if (promptEl && !p.prompt) promptEl.focus();
  }

  async function openAndPlan(payload) {
    const p = payload || {};
    openYtTool("newVideoForm", { forceOpen: true });
    const titleEl = document.getElementById("newVideoTitle");
    const topicEl = document.getElementById("newVideoTopic");
    if (titleEl && p.title) titleEl.value = p.title;
    if (topicEl && p.topic) topicEl.value = p.topic;
    if (titleEl) titleEl.focus();
  }

  function renderThumbJob(job) {
    const stageEl = document.getElementById("thumbJobStage");
    if (!stageEl || !job) return;
    stageEl.classList.remove("hidden");
    const st = String(job.status || "QUEUED");
    const label = job.stage_label || THUMB_STAGE_COPY[st] || "Painting thumbnail...";
    const pct = Math.max(10, Math.min(100, Number(job.progress_pct || (st === "READY" ? 100 : 30))));
    const errLine = st === "FAILED"
      ? '<p class="gate-error">' + App.esc(job.error || "Thumbnail studio hit a bump. Try again!") + "</p>"
      : "";
    stageEl.innerHTML =
      '<div class="job-stage-top">' +
      '<span class="job-stage-label">' + App.esc(label) + "</span>" +
      '<span class="status-pill ' + (st === "FAILED" ? "status-blush" : "status-teal") + '">' + App.esc(pct + "%") + "</span>" +
      "</div>" +
      '<progress class="progress-meter" max="100" value="' + pct + '"></progress>' +
      errLine;
  }

  function renderThumbResult(job) {
    const resEl = document.getElementById("thumbResultStage");
    if (!resEl) return;
    const item = job.vault_item || {
      id: job.vault_item_id || job.id,
      title: job.title || "YouTube Thumbnail",
      urls: {
        stream: "/api/aux/vault/" + encodeURIComponent(job.vault_item_id || job.id) + "/download?fmt=png&inline=1",
        png: "/api/aux/vault/" + encodeURIComponent(job.vault_item_id || job.id) + "/download?fmt=png",
      },
    };
    const imgUrl = App.safeUrl((item.urls && (item.urls.stream || item.urls.png)) ||
      ("/api/aux/vault/" + encodeURIComponent(item.id) + "/download?fmt=png&inline=1"));
    const pngUrl = App.safeUrl((item.urls && item.urls.png) ||
      ("/api/aux/vault/" + encodeURIComponent(item.id) + "/download?fmt=png"));

    resEl.classList.remove("hidden");
    resEl.innerHTML =
      '<button type="button" id="thumbResPreviewBtn" class="thumb-preview-btn">' +
      '<img id="thumbResImg" class="thumb-preview-img" alt="' + App.esc(item.title || "16:9 Thumbnail") + '">' +
      "</button>" +
      '<div class="vault-actions-row">' +
      '<button type="button" class="btn btn-teal btn-sm" data-dl-url="' + App.esc(pngUrl) + '" data-dl-name="' + App.esc((item.title || "thumbnail") + ".png") + '">Download PNG</button>' +
      '<button type="button" class="btn btn-ghost btn-sm" data-jump-tab="vault">View in My Vault</button>' +
      "</div>";

    const img = document.getElementById("thumbResImg");
    if (img) App.attachMediaFallback(img, imgUrl);
    const previewBtn = document.getElementById("thumbResPreviewBtn");
    if (previewBtn) {
      previewBtn.addEventListener("click", () => App.openLightbox(imgUrl, item.title || "16:9 Thumbnail"));
    }
  }

  async function pollThumbJob(jobId) {
    window.clearTimeout(ytState.thumbPollTimer);
    const res = await App.api("/api/aux/studio/jobs/" + encodeURIComponent(jobId));
    if (!res.ok || !res.data || !res.data.job) {
      ytState.thumbPollTimer = window.setTimeout(() => pollThumbJob(jobId), 3000);
      return;
    }
    const job = res.data.job;
    renderThumbJob(job);

    if (job.status === "READY") {
      const btn = document.getElementById("makeThumbBtn");
      if (btn) btn.disabled = false;
      App.orbAction("success", "boom", "Thumbnail ready!");
      App.toast("Your 16:9 thumbnail is ready!", "success");
      renderThumbResult(job);
      loadProjects();
      if (App.modules.studio && App.modules.studio.loadVault) {
        App.modules.studio.loadVault();
      }
      return;
    }
    if (job.status === "FAILED") {
      const btn = document.getElementById("makeThumbBtn");
      if (btn) btn.disabled = false;
      return;
    }

    ytState.thumbPollTimer = window.setTimeout(() => pollThumbJob(jobId), 2500);
  }

  async function handleMakeThumbnail(e) {
    e.preventDefault();
    const prompt = String((document.getElementById("thumbPrompt") || {}).value || "").trim();
    const title = String((document.getElementById("thumbTitle") || {}).value || "").trim();
    const projectId = String((document.getElementById("thumbProjectSelect") || {}).value || "").trim();

    if (!prompt) {
      App.toast("Describe what you want in your thumbnail first!", "warn");
      return;
    }

    const btn = document.getElementById("makeThumbBtn");
    if (btn) btn.disabled = true;
    const resEl = document.getElementById("thumbResultStage");
    if (resEl) resEl.classList.add("hidden");

    const payload = { prompt, style: ytState.thumbStyle };
    if (title) payload.title = title;
    if (projectId) payload.project_id = projectId;

    App.orbAction("acting", "spark", "Painting thumbnail...");
    const res = await App.api("/api/aux/studio/thumbnail", {
      method: "POST",
      body: payload,
    });

    if (res.ok && res.data && res.data.job) {
      renderThumbJob(res.data.job);
      pollThumbJob(res.data.job.id);
    } else {
      if (btn) btn.disabled = false;
      const errMsg = (res.data && (res.data.message || res.data.error)) || "Could not start Thumbnail Maker right now.";
      App.toast(errMsg, "error");
    }
  }

  /* ========================
     MUSIC VIDEO & SHORTS VISUALIZER (R1-A)
     ======================== */
  function updateVizPreviewFrame() {
    const frame = document.getElementById("vizCropFrame");
    const label = document.getElementById("vizCropLabel");
    const img = document.getElementById("vizCoverPreviewImg");
    const coverSel = document.getElementById("vizCoverSelect");
    if (frame) {
      frame.classList.toggle("is-aspect-16x9", ytState.vizAspect === "16:9");
      frame.classList.toggle("is-aspect-9x16", ytState.vizAspect === "9:16");
      frame.classList.toggle("is-mode-bars", ytState.vizMode === "bars");
      frame.classList.toggle("is-mode-wave", ytState.vizMode === "wave");
    }
    if (label) {
      label.textContent = ytState.vizAspect === "9:16" ? "9:16 YouTube Short" : "16:9 YouTube Widescreen";
    }
    document.querySelectorAll("#vizModePills [data-viz-mode]").forEach((pill) => {
      const active = pill.getAttribute("data-viz-mode") === ytState.vizMode;
      pill.classList.toggle("is-selected", active);
      pill.setAttribute("aria-checked", active ? "true" : "false");
    });
    document.querySelectorAll("#vizPreviewAspectPills [data-viz-aspect]").forEach((pill) => {
      const active = pill.getAttribute("data-viz-aspect") === ytState.vizAspect;
      pill.classList.toggle("is-selected", active);
      pill.setAttribute("aria-checked", active ? "true" : "false");
    });

    if (img && coverSel) {
      const coverId = coverSel.value;
      const thumb = App.state.vaultItems.find((v) => v.id === coverId);
      if (thumb) {
        const url = (thumb.urls && (thumb.urls.stream || thumb.urls.png)) ||
          ("/api/aux/vault/" + encodeURIComponent(thumb.id) + "/download?fmt=png&inline=1");
        img.classList.remove("hidden");
        App.attachMediaFallback(img, url);
      } else {
        img.classList.add("hidden");
        img.removeAttribute("src");
      }
    }
  }

  function isVaultItemActive(v) {
    if (typeof App.isVaultItemActive === "function") {
      return App.isVaultItemActive(v);
    }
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
    if (typeof App.sortPinnedFirst === "function") {
      return App.sortPinnedFirst(items);
    }
    if (!Array.isArray(items)) return [];
    return items.filter((v) => v && v.pinned === true).concat(items.filter((v) => !v || v.pinned !== true));
  }

  function formatPickerLabel(v) {
    const base = String((v && (v.title || v.id)) || "");
    return v && v.pinned === true ? ("(Pinned) " + base) : base;
  }

  function isYoutubeThumbnailItem(v) {
    if (!isVaultItemActive(v)) return false;
    const cat = String(v.category || "").toLowerCase();
    const kind = String(v.kind || "").toLowerCase();
    if (cat === "pack_icon" || kind === "pack_icon") return false;
    return cat === "thumbnail" || kind === "thumbnail" || kind === "overlay_thumb";
  }

  function isActiveAudioItem(v) {
    if (!isVaultItemActive(v)) return false;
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

  function isUnstampedCover(v) {
    if (!v) return false;
    const kind = String(v.kind || "").toLowerCase();
    const srcAct = String(v.source_action || v.source_kind || "").toLowerCase();
    if (kind === "overlay_thumb" || srcAct === "overlay_thumb") return false;
    if (v.overlay_text || (v.meta && v.meta.overlay_text)) return false;
    if (/\bstamp(?:ed)?\b|hook cover/i.test(String(v.title || ""))) return false;
    if (/\bstamped\s+thumbnail\b/i.test(String(v.about || v.prompt || ""))) return false;
    return true;
  }

  function syncVisualizerSelects() {
    const songSel = document.getElementById("vizSongSelect");
    const coverSel = document.getElementById("vizCoverSelect");
    const items = Array.isArray(App.state.vaultItems) ? App.state.vaultItems : [];
    const audioItems = sortPinnedFirst(items.filter(isActiveAudioItem));
    const thumbItems = sortPinnedFirst(items.filter(isYoutubeThumbnailItem));

    if (songSel) {
      const prev = songSel.value;
      if (!audioItems.length) {
        songSel.innerHTML = '<option value="">Make a song in Song Lab first...</option>';
      } else {
        songSel.innerHTML = audioItems.map((v) =>
          '<option value="' + App.esc(v.id) + '">' + App.esc(formatPickerLabel(v)) + "</option>"
        ).join("");
        if (prev && audioItems.some((v) => v.id === prev)) songSel.value = prev;
      }
    }

    if (coverSel) {
      const prevCover = coverSel.value;
      const opts = ['<option value="">Astra Purple Voxel Glow (Auto)</option>'].concat(
        thumbItems.map((v) => '<option value="' + App.esc(v.id) + '">' + App.esc(formatPickerLabel(v)) + "</option>")
      );
      coverSel.innerHTML = opts.join("");
      if (prevCover && thumbItems.some((v) => v.id === prevCover)) coverSel.value = prevCover;
    }

    const stampSel = document.getElementById("stampCoverSelect");
    if (stampSel) {
      const prevStamp = ytState.explicitStampSelection || stampSel.value;
      if (!thumbItems.length) {
        stampSel.innerHTML = '<option value="">Make a 16:9 thumbnail above first...</option>';
      } else {
        // R10-POLISH: prefer unstamped cover PNGs by default, while preserving explicit user selection!
        const unstamped = thumbItems.filter(isUnstampedCover);
        const ordered = unstamped.concat(thumbItems.filter((v) => !isUnstampedCover(v)));
        stampSel.innerHTML = ordered.map((v) =>
          '<option value="' + App.esc(v.id) + '">' + App.esc(v.title || v.id) + "</option>"
        ).join("");
        if (prevStamp && ordered.some((v) => v.id === prevStamp)) {
          stampSel.value = prevStamp;
        } else {
          stampSel.value = ordered[0].id;
        }
      }
      loadStampCoverImage();
    }

    syncAbSelects(thumbItems);
    updateVizPreviewFrame();
    const ytList = document.getElementById("ytProjectsList");
    if (ytList && ytState.oauth.connected) {
      mountYoutubeUploadDrawers(ytList);
    }
  }

  /* ========================
     R8-D: YOUTUBE THUMBNAIL MOBILE-FEED A/B PREVIEW (100% client-side, textContent)
     ======================== */
  function truncateApprox(text, maxChars) {
    const clean = String(text || "").trim();
    if (!clean) return "Your awesome YouTube video title goes here!";
    if (clean.length <= maxChars) return clean;
    return clean.slice(0, Math.max(1, maxChars - 3)).trimEnd() + "...";
  }

  function syncAbSelects(thumbItems) {
    const items = Array.isArray(thumbItems)
      ? thumbItems.filter(isYoutubeThumbnailItem)
      : App.state.vaultItems.filter(isYoutubeThumbnailItem);
    const selA = document.getElementById("abThumbASelect");
    const selB = document.getElementById("abThumbBSelect");

    if (selA) {
      const prevA = selA.value;
      selA.textContent = "";
      if (!items.length) {
        const opt = document.createElement("option");
        opt.value = "";
        opt.textContent = "Make a 16:9 thumbnail first...";
        selA.appendChild(opt);
      } else {
        items.forEach((v) => {
          const opt = document.createElement("option");
          opt.value = v.id;
          opt.textContent = v.title || v.id;
          selA.appendChild(opt);
        });
        selA.value = (prevA && items.some((v) => v.id === prevA)) ? prevA : items[0].id;
      }
    }

    if (selB) {
      const prevB = selB.value;
      selB.textContent = "";
      const noneOpt = document.createElement("option");
      noneOpt.value = "";
      noneOpt.textContent = "Compare single thumbnail";
      selB.appendChild(noneOpt);
      items.forEach((v) => {
        const opt = document.createElement("option");
        opt.value = v.id;
        opt.textContent = v.title || v.id;
        selB.appendChild(opt);
      });
      if (prevB && items.some((v) => v.id === prevB)) {
        selB.value = prevB;
      } else if (items.length >= 2) {
        selB.value = items[1].id;
      } else {
        selB.value = "";
      }
    }

    renderAbPreview();
  }

  function buildAbColumn(slotLabel, thumbItem, sharedTitle) {
    const col = document.createElement("div");
    col.className = "ab-column";
    col.setAttribute("data-ab-col", slotLabel);

    const head = document.createElement("div");
    head.className = "card-head-row";
    const pill = document.createElement("span");
    pill.className = "status-pill " + (slotLabel === "A" ? "status-teal" : "status-purple");
    pill.textContent = "Option " + slotLabel;
    const sub = document.createElement("span");
    sub.className = "helper-note";
    sub.textContent = thumbItem ? String(thumbItem.title || "Thumbnail") : "No thumbnail selected";
    head.appendChild(pill);
    head.appendChild(sub);
    col.appendChild(head);

    if (!thumbItem) {
      const p = document.createElement("p");
      p.className = "helper-note";
      p.textContent = "Pick a second Vault thumbnail above to compare A vs B side by side!";
      col.appendChild(p);
      return col;
    }

    const imgUrl = App.safeUrl(
      (thumbItem.urls && (thumbItem.urls.stream || thumbItem.urls.png)) ||
      ("/api/aux/vault/" + encodeURIComponent(thumbItem.id) + "/download?fmt=png&inline=1")
    );

    // 1. Mobile Home Feed Preview (320x180)
    const homeBlock = document.createElement("div");
    homeBlock.className = "ab-feed-block";
    const homeLbl = document.createElement("span");
    homeLbl.className = "plan-label";
    homeLbl.textContent = "Mobile Home Feed (320x180)";
    const homeCard = document.createElement("div");
    homeCard.className = "ab-home-card";
    const homeThumb = document.createElement("div");
    homeThumb.className = "ab-thumb-wrap ab-thumb-home";
    const homeImg = document.createElement("img");
    homeImg.className = "ab-thumb-img";
    homeImg.alt = "Option " + slotLabel + " mobile home preview";
    App.attachMediaFallback(homeImg, imgUrl);
    const homeDur = document.createElement("span");
    homeDur.className = "ab-duration-pill";
    homeDur.textContent = "08:42";
    homeThumb.appendChild(homeImg);
    homeThumb.appendChild(homeDur);

    const homeTitle = document.createElement("p");
    homeTitle.className = "ab-feed-title";
    homeTitle.textContent = truncateApprox(sharedTitle, 55);
    const homeMeta = document.createElement("p");
    homeMeta.className = "ab-feed-meta";
    homeMeta.textContent = "Creator | Approx ~55-char preview";

    homeCard.appendChild(homeThumb);
    homeCard.appendChild(homeTitle);
    homeCard.appendChild(homeMeta);
    homeBlock.appendChild(homeLbl);
    homeBlock.appendChild(homeCard);
    col.appendChild(homeBlock);

    // 2. Suggested Video Preview (168x94)
    const sugBlock = document.createElement("div");
    sugBlock.className = "ab-feed-block";
    const sugLbl = document.createElement("span");
    sugLbl.className = "plan-label";
    sugLbl.textContent = "Suggested Sidebar (168x94)";
    const sugRow = document.createElement("div");
    sugRow.className = "ab-suggested-row";
    const sugThumb = document.createElement("div");
    sugThumb.className = "ab-thumb-wrap ab-thumb-suggested";
    const sugImg = document.createElement("img");
    sugImg.className = "ab-thumb-img";
    sugImg.alt = "Option " + slotLabel + " suggested preview";
    App.attachMediaFallback(sugImg, imgUrl);
    const sugDur = document.createElement("span");
    sugDur.className = "ab-duration-pill";
    sugDur.textContent = "08:42";
    sugThumb.appendChild(sugImg);
    sugThumb.appendChild(sugDur);

    const sugMetaWrap = document.createElement("div");
    sugMetaWrap.className = "ab-suggested-meta";
    const sugTitle = document.createElement("p");
    sugTitle.className = "ab-feed-title";
    sugTitle.textContent = truncateApprox(sharedTitle, 46);
    const sugMeta = document.createElement("p");
    sugMeta.className = "ab-feed-meta";
    sugMeta.textContent = "Approx ~46-char preview";
    sugMetaWrap.appendChild(sugTitle);
    sugMetaWrap.appendChild(sugMeta);

    sugRow.appendChild(sugThumb);
    sugRow.appendChild(sugMetaWrap);
    sugBlock.appendChild(sugLbl);
    sugBlock.appendChild(sugRow);
    col.appendChild(sugBlock);

    return col;
  }

  function renderAbPreview() {
    const stage = document.getElementById("abStage");
    const selA = document.getElementById("abThumbASelect");
    const selB = document.getElementById("abThumbBSelect");
    const titleInp = document.getElementById("abTitleInput");
    const noteEl = document.getElementById("abTruncNote");
    const toggleWrap = document.getElementById("abMobileToggle");
    if (!stage) return;

    const idA = String((selA && selA.value) || "").trim();
    const idB = String((selB && selB.value) || "").trim();
    const sharedTitle = String((titleInp && titleInp.value) || "").trim();
    const thumbA = idA ? App.state.vaultItems.find((v) => v.id === idA) : null;
    const thumbB = idB ? App.state.vaultItems.find((v) => v.id === idB) : null;

    if (noteEl) {
      const len = sharedTitle.length;
      const homeCut = len > 55 ? "may trim on Home (~55)" : "fits Home (~55)";
      const sugCut = len > 46 ? "may trim in Suggested (~46)" : "fits Suggested (~46)";
      noteEl.textContent = len
        ? ("Approximate length check (" + len + " chars): " + homeCut + ", " + sugCut + ".")
        : "Approximate truncation check: ~55 chars on Mobile Home, ~46 chars in Suggested.";
    }

    if (!thumbB && ytState.abActiveSlot === "B") {
      ytState.abActiveSlot = "A";
    }
    if (toggleWrap) {
      toggleWrap.classList.toggle("hidden", !thumbB);
      toggleWrap.querySelectorAll("[data-ab-slot]").forEach((btn) => {
        const active = btn.getAttribute("data-ab-slot") === ytState.abActiveSlot;
        btn.classList.toggle("is-selected", active);
        btn.setAttribute("aria-selected", active ? "true" : "false");
      });
    }

    stage.classList.toggle("is-showing-a", ytState.abActiveSlot === "A");
    stage.classList.toggle("is-showing-b", ytState.abActiveSlot === "B");
    stage.textContent = "";

    if (!thumbA && !thumbB) {
      const p = document.createElement("p");
      p.className = "helper-note";
      p.textContent = "Create or stamp a 16:9 thumbnail above, then test how it looks at real phone sizes here!";
      stage.appendChild(p);
      return;
    }

    stage.appendChild(buildAbColumn("A", thumbA, sharedTitle));
    stage.appendChild(buildAbColumn("B", thumbB, sharedTitle));
  }

  /* ========================
     R4-E: CANVAS-2D THUMBNAIL TEXT STAMP COMPOSER (1280x720)
     ======================== */
  async function loadStampCoverImage() {
    const sel = document.getElementById("stampCoverSelect");
    const coverId = String((sel && sel.value) || "").trim();
    if (!coverId) {
      ytState.stampLoadedId = "";
      ytState.stampImage = null;
      drawStampCanvas();
      return;
    }
    if (ytState.stampLoadedId === coverId && ytState.stampImage) {
      drawStampCanvas();
      return;
    }

    const thumb = App.state.vaultItems.find((v) => v.id === coverId);
    const url = App.safeUrl(
      (thumb && thumb.urls && (thumb.urls.stream || thumb.urls.png)) ||
      ("/api/aux/vault/" + encodeURIComponent(coverId) + "/download?fmt=png&inline=1")
    );
    if (!url) {
      drawStampCanvas();
      return;
    }

    try {
      const headers = {};
      if (App.state.sessionId) headers["X-Aux-Session"] = App.state.sessionId;
      const resp = await fetch(url, { credentials: "same-origin", headers });
      if (!resp.ok) {
        drawStampCanvas();
        return;
      }
      const blob = await resp.blob();
      const objUrl = URL.createObjectURL(blob);
      const img = new Image();
      img.onload = () => {
        ytState.stampLoadedId = coverId;
        ytState.stampImage = img;
        URL.revokeObjectURL(objUrl);
        drawStampCanvas();
      };
      img.onerror = () => {
        URL.revokeObjectURL(objUrl);
        drawStampCanvas();
      };
      img.src = objUrl;
    } catch (_err) {
      drawStampCanvas();
    }
  }

  function wrapStampLines(ctx, text, maxWidth) {
    const words = String(text || "").trim().split(/\s+/).filter(Boolean);
    if (!words.length) return [];
    const lines = [];
    let current = words[0];
    for (let i = 1; i < words.length; i += 1) {
      const candidate = current + " " + words[i];
      if (ctx.measureText(candidate).width <= maxWidth) {
        current = candidate;
      } else {
        lines.push(current);
        current = words[i];
      }
    }
    lines.push(current);
    return lines.slice(0, 3);
  }

  function drawStampCanvas(opts) {
    const options = opts || {};
    const includeGuide = typeof options.includeGuide === "boolean"
      ? options.includeGuide
      : Boolean(ytState.stampShowGuide);
    const canvas = document.getElementById("thumbStampCanvas");
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const W = 1280;
    const H = 720;
    ctx.clearRect(0, 0, W, H);

    if (ytState.stampImage) {
      const img = ytState.stampImage;
      const scale = Math.max(W / Math.max(1, img.width), H / Math.max(1, img.height));
      const dw = img.width * scale;
      const dh = img.height * scale;
      ctx.drawImage(img, (W - dw) / 2, (H - dh) / 2, dw, dh);
    } else {
      const grad = ctx.createLinearGradient(0, 0, W, H);
      grad.addColorStop(0, "#1C1630");
      grad.addColorStop(0.55, "#151125");
      grad.addColorStop(1, "#100C20");
      ctx.fillStyle = grad;
      ctx.fillRect(0, 0, W, H);
      ctx.strokeStyle = "rgba(168, 131, 255, 0.16)";
      ctx.lineWidth = 2;
      for (let x = 0; x < W; x += 64) {
        ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, H); ctx.stroke();
      }
      for (let y = 0; y < H; y += 64) {
        ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(W, y); ctx.stroke();
      }
    }

    const rawText = String((document.getElementById("stampTextInput") || {}).value || "").trim();
    const warnEl = document.getElementById("stampOverflowNote");
    if (rawText) {
      const display = rawText.toUpperCase();
      const palette = STAMP_COLORS[ytState.stampColor] || STAMP_COLORS.teal;
      const layout = ytState.stampLayout || "bottom_left_safe";
      const isTopLeft = layout === "top_left";
      const isTopBanner = layout === "top_banner";
      const isBottomLeftSafe = layout === "bottom_left_safe";
      const maxW = isBottomLeftSafe ? 940 : isTopLeft ? 820 : 1120;
      let fontSize = display.length > 26 ? 78 : display.length > 16 ? 92 : 108;

      ctx.font = '700 ' + fontSize + 'px "Space Grotesk", system-ui, sans-serif';
      const lines = wrapStampLines(ctx, display, maxW);
      const widest = lines.reduce((acc, l) => Math.max(acc, ctx.measureText(l).width), 0);
      if (warnEl) {
        const crowded = lines.length >= 3 || widest > maxW * 0.94 || display.length > 36;
        warnEl.classList.toggle("hidden", !crowded);
      }

      const lineH = Math.round(fontSize * 1.14);
      const blockH = lines.length * lineH + 44;

      if (isTopLeft) {
        ctx.fillStyle = palette.pill;
        ctx.fillRect(42, 42, Math.min(W - 84, Math.max(360, widest + 72)), blockH);
        ctx.strokeStyle = palette.fill;
        ctx.lineWidth = 6;
        ctx.strokeRect(42, 42, Math.min(W - 84, Math.max(360, widest + 72)), blockH);
      } else if (isTopBanner) {
        const tGrad = ctx.createLinearGradient(0, 0, 0, blockH + 76);
        tGrad.addColorStop(0, "rgba(16, 12, 32, 0.94)");
        tGrad.addColorStop(0.7, "rgba(16, 12, 32, 0.78)");
        tGrad.addColorStop(1, "rgba(16, 12, 32, 0)");
        ctx.fillStyle = tGrad;
        ctx.fillRect(0, 0, W, blockH + 76);
      } else {
        const bannerY = H - blockH - 36;
        const bGrad = ctx.createLinearGradient(0, bannerY - 40, 0, H);
        bGrad.addColorStop(0, "rgba(16, 12, 32, 0)");
        bGrad.addColorStop(0.35, "rgba(16, 12, 32, 0.82)");
        bGrad.addColorStop(1, "rgba(16, 12, 32, 0.94)");
        ctx.fillStyle = bGrad;
        ctx.fillRect(0, bannerY - 40, W, H - bannerY + 40);
      }

      ctx.textBaseline = "top";
      ctx.textAlign = (isTopLeft || isBottomLeftSafe) ? "left" : "center";
      ctx.lineJoin = "round";
      ctx.lineWidth = Math.max(12, Math.round(fontSize * 0.16));
      ctx.strokeStyle = "#100C20";
      ctx.shadowColor = palette.glow;
      ctx.shadowBlur = 18;
      ctx.fillStyle = palette.fill;

      const startX = isBottomLeftSafe ? 48 : isTopLeft ? 78 : W / 2;
      const startY = isTopLeft ? 64 : isTopBanner ? 34 : (H - blockH - 12);

      lines.forEach((line, idx) => {
        const y = startY + idx * lineH;
        ctx.strokeText(line, startX, y, maxW);
        ctx.fillText(line, startX, y, maxW);
      });
      ctx.shadowBlur = 0;
    } else if (warnEl) {
      warnEl.classList.add("hidden");
    }

    // R9-C: Preview-only 08:42 Safe-Zone Guide (x: 1030..1256, y: 618..696). NEVER drawn on PNG export!
    if (includeGuide) {
      ctx.save();
      ctx.fillStyle = "rgba(10, 8, 18, 0.86)";
      ctx.fillRect(1030, 618, 226, 78);
      ctx.strokeStyle = "#FFD39A";
      ctx.lineWidth = 4;
      ctx.setLineDash([10, 8]);
      ctx.strokeRect(1030, 618, 226, 78);
      ctx.setLineDash([]);
      ctx.fillStyle = "#FFFFFF";
      ctx.font = '700 42px "Space Grotesk", system-ui, sans-serif';
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText("08:42", 1143, 657);
      ctx.fillStyle = "#FFD39A";
      ctx.font = '700 20px "Space Grotesk", system-ui, sans-serif';
      ctx.fillText("TIMER SAFE ZONE", 1143, 602);
      ctx.restore();
    }
  }

  async function handleSaveStampThumb() {
    const sel = document.getElementById("stampCoverSelect");
    const textEl = document.getElementById("stampTextInput");
    const titleEl = document.getElementById("stampTitleInput");
    const canvas = document.getElementById("thumbStampCanvas");
    const btn = document.getElementById("saveStampThumbBtn");

    const coverId = String((sel && sel.value) || "").trim();
    const overlayText = String((textEl && textEl.value) || "").trim();
    const title = String((titleEl && titleEl.value) || "").trim();

    if (!coverId) {
      App.toast("Pick a 16:9 Vault thumbnail first!", "warn");
      return;
    }
    if (!overlayText) {
      App.toast("Type your big YouTube hook text first!", "warn");
      return;
    }
    if (!canvas) return;

    // Export strictly WITHOUT the 08:42 preview guide, then restore preview guide!
    drawStampCanvas({ includeGuide: false });
    let pngBase64 = "";
    try {
      const dataUrl = canvas.toDataURL("image/png");
      pngBase64 = dataUrl.replace(/^data:image\/png;base64,/, "");
    } catch (_err) {
      drawStampCanvas({ includeGuide: ytState.stampShowGuide });
      App.toast("Could not read canvas pixels. Try refreshing the page!", "error");
      return;
    }
    drawStampCanvas({ includeGuide: ytState.stampShowGuide });

    if (btn) {
      btn.disabled = true;
      btn.textContent = "Saving PNG...";
    }
    App.orbAction("acting", "spark", "Stamping thumbnail...");

    const body = { png_base64: pngBase64, overlay_text: overlayText };
    if (title) body.title = title;

    const res = await App.api("/api/aux/vault/" + encodeURIComponent(coverId) + "/overlay-thumb", {
      method: "POST",
      body,
    });

    if (btn) {
      btn.disabled = false;
      btn.textContent = "Save Stamped Thumbnail";
    }

    if (res.ok && res.data && res.data.item) {
      if (titleEl) titleEl.value = "";
      App.orbAction("success", "boom", "Thumbnail stamped!");
      App.toast("Awesome! Your stamped 1280x720 thumbnail is saved in My Vault!", "success");
      if (App.modules.studio && App.modules.studio.loadVault) {
        await App.modules.studio.loadVault();
      }
      loadProjects();
    } else {
      const errMsg = (res.data && (res.data.message || res.data.error)) || "Could not save stamped thumbnail right now.";
      App.toast(errMsg, "error");
    }
  }

  function sanitizeFilenameStem(title, fallback) {
    const fb = String(fallback || "aux-creation");
    const low = String(title || "").trim().toLowerCase().replace(/ /g, "_");
    const slug = low.replace(/[^a-z0-9_-]+/g, "_").replace(/^[_-]+|[_-]+$/g, "");
    return slug.slice(0, 48) || fb;
  }

  function computeDropKitPreviewFiles(proj) {
    const p = proj || {};
    const slug = sanitizeFilenameStem(p.title, p.id || "video-kit");
    const linked = Array.isArray(p.linked_items) ? p.linked_items : [];
    const vaultMap = new Map(App.state.vaultItems.map((v) => [v.id, v]));

    let activeAudio = null;
    let activeCover = null;
    linked.forEach((item) => {
      if (!item || !item.id) return;
      const full = vaultMap.get(item.id);
      if (!full) return;
      if (!activeCover && isYoutubeThumbnailItem(full)) {
        activeCover = full;
      } else if (!activeAudio && isActiveAudioItem(full)) {
        activeAudio = full;
      }
    });

    const files = [
      slug + ".mp4",
      "masters/" + slug + ".mp3",
      "masters/" + slug + ".wav",
    ];
    if (activeCover) {
      files.push("masters/" + slug + "-thumb.png");
    }
    files.push("bedrock/" + slug + ".mcpack");
    files.push("README.txt");

    const unstampedCoverId = (activeCover && isUnstampedCover(activeCover)) ? activeCover.id : "";
    return {
      slug,
      hasAudio: Boolean(activeAudio),
      hasCover: Boolean(activeCover),
      unstampedCoverId,
      files,
    };
  }

  function openStampCoverForItem(coverId) {
    if (!coverId) return;
    const item = App.state.vaultItems.find((v) => v.id === coverId);
    if (!item || !isYoutubeThumbnailItem(item) || !isUnstampedCover(item)) {
      App.toast("Pick an unstamped 16:9 cover first before stamping!", "warn");
      return;
    }
    openYtTool("thumbStampCard", { forceOpen: true });
    syncVisualizerSelects();
    const stampSel = document.getElementById("stampCoverSelect");
    if (stampSel && hasSelectOption(stampSel, coverId)) {
      stampSel.value = coverId;
      ytState.explicitStampSelection = coverId;
      loadStampCoverImage();
    }
    const card = document.getElementById("thumbStampCard");
    if (card) {
      card.scrollIntoView({ behavior: "smooth", block: "start" });
      flashGuidedFocus(card);
    }
  }

  function renderDropKitPreviewInto(mount, proj) {
    if (!mount || !proj) return;
    mount.textContent = "";
    const preview = computeDropKitPreviewFiles(proj);

    const box = document.createElement("div");
    box.className = "drop-kit-preview-box";
    box.setAttribute("data-drop-preview-slug", preview.slug);

    const head = document.createElement("div");
    head.className = "drop-kit-preview-head";

    const lbl = document.createElement("span");
    lbl.className = "plan-label";
    lbl.textContent = "What's Inside Your Drop Kit";
    head.appendChild(lbl);

    if (preview.unstampedCoverId) {
      const stampBtn = document.createElement("button");
      stampBtn.type = "button";
      stampBtn.className = "btn btn-ghost btn-sm drop-stamp-jump-btn";
      stampBtn.setAttribute("data-stamp-cover-jump", preview.unstampedCoverId);
      stampBtn.textContent = "Stamp This Cover";
      stampBtn.title = "Open Stamp Cover tool with this unstamped 16:9 thumbnail selected.";
      stampBtn.addEventListener("click", () => openStampCoverForItem(preview.unstampedCoverId));
      head.appendChild(stampBtn);
    }

    box.appendChild(head);

    // R30 Human UX Pass 5: friendly plain-English Drop Kit contents (no raw masters/ or bedrock/ paths!)
    const friendlyLabels = ["16:9 Music Video", "Master Song"];
    if (preview.hasCover) {
      friendlyLabels.push("YouTube Thumbnail");
    }
    friendlyLabels.push("Minecraft Jukebox Pack");
    friendlyLabels.push("Chapters & Hook Sheet");

    const list = document.createElement("div");
    list.className = "drop-kit-file-chips";
    friendlyLabels.forEach((label) => {
      const chip = document.createElement("span");
      chip.className = "drop-kit-file-chip";
      chip.textContent = label;
      list.appendChild(chip);
    });
    box.appendChild(list);

    mount.appendChild(box);
  }

  function mountDropKitPreviews(listEl) {
    if (!listEl) return;
    listEl.querySelectorAll("[data-drop-preview-mount]").forEach((mount) => {
      const pid = mount.getAttribute("data-drop-preview-mount") || "";
      const proj = App.state.projects.find((p) => p.id === pid);
      if (proj) renderDropKitPreviewInto(mount, proj);
    });
  }

  function openVisualizerForSong(songId, coverId, aspect) {
    openYtTool("visualizerCard", { forceOpen: true });
    syncVisualizerSelects();
    const songSel = document.getElementById("vizSongSelect");
    const coverSel = document.getElementById("vizCoverSelect");
    if (songSel && hasSelectOption(songSel, songId)) songSel.value = songId;
    if (coverSel && hasSelectOption(coverSel, coverId)) coverSel.value = coverId;
    if (aspect === "9:16" || aspect === "16:9") ytState.vizAspect = aspect;
    updateVizPreviewFrame();
    const card = document.getElementById("visualizerCard");
    if (card) card.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function setVizButtonsBusy(busy) {
    const b16 = document.getElementById("makeViz16x9Btn");
    const b9 = document.getElementById("makeViz9x16Btn");
    if (b16) b16.disabled = Boolean(busy);
    if (b9) b9.disabled = Boolean(busy);
  }

  function renderVizJob(job) {
    const stageEl = document.getElementById("vizJobStage");
    if (!stageEl || !job) return;
    stageEl.classList.remove("hidden");
    const st = String(job.status || "QUEUED");
    const label = job.stage_label || VIZ_STAGE_COPY[st] || "Rendering visualizer...";
    const pct = Math.max(10, Math.min(100, Number(job.progress_pct || (st === "READY" ? 100 : 35))));
    const errLine = st === "FAILED"
      ? '<p class="gate-error">' + App.esc(job.error || "Could not render that video. Try again!") + "</p>"
      : "";
    stageEl.innerHTML =
      '<div class="job-stage-top">' +
      '<span class="job-stage-label">' + App.esc(label) + "</span>" +
      '<span class="status-pill ' + (st === "FAILED" ? "status-blush" : "status-teal") + '">' + App.esc(pct + "%") + "</span>" +
      "</div>" +
      '<progress class="progress-meter" max="100" value="' + pct + '"></progress>' +
      errLine;
  }

  function renderVizResult(job) {
    const resEl = document.getElementById("vizResultStage");
    if (!resEl || !job) return;
    const isShort = String(job.kind || "") === "visualizer_9x16";
    const item = job.vault_item || {};
    const itemId = item.id || job.vault_item_id || "";
    const urls = item.urls || {};
    const fmt = isShort ? "shorts_mp4" : "mp4";
    const streamUrl = App.safeUrl(
      (isShort ? urls.shorts_mp4_stream : urls.mp4_stream) ||
      ("/api/aux/vault/" + encodeURIComponent(itemId) + "/download?fmt=" + fmt + "&inline=1")
    );
    const dlUrl = App.safeUrl(
      (isShort ? urls.shorts_mp4 : urls.mp4) ||
      ("/api/aux/vault/" + encodeURIComponent(itemId) + "/download?fmt=" + fmt)
    );
    const safeName = String(item.title || job.title || "aux-video").replace(/[^a-zA-Z0-9_-]+/g, "-").slice(0, 48) || "aux-video";

    resEl.classList.remove("hidden");
    resEl.innerHTML =
      '<div class="card-head-row">' +
      '<div><span class="status-pill status-teal">' + (isShort ? "9:16 Short Ready!" : "16:9 Music Video Ready!") + "</span>" +
      '<h4 class="vault-title">' + App.esc(item.title || job.title || "Your Music Video") + "</h4></div>" +
      "</div>" +
      '<video id="vizResultVideo" class="viz-video-player' + (isShort ? " is-vertical" : "") + '" controls playsinline></video>' +
      '<div class="vault-actions-row">' +
      '<button type="button" class="btn btn-teal btn-sm" data-dl-url="' + App.esc(dlUrl) + '" data-dl-name="' + App.esc(safeName + (isShort ? "-short-9x16.mp4" : "-16x9.mp4")) + '">' +
      (isShort ? "Download 9:16 Short (.mp4)" : "Download 16:9 Video (.mp4)") +
      "</button>" +
      '<button type="button" class="btn btn-ghost btn-sm" data-jump-tab="vault">View in My Vault</button>' +
      "</div>";

    const vid = document.getElementById("vizResultVideo");
    if (vid && streamUrl) App.attachMediaFallback(vid, streamUrl);
  }

  async function pollVizJob(jobId) {
    window.clearTimeout(ytState.vizPollTimer);
    const res = await App.api("/api/aux/studio/jobs/" + encodeURIComponent(jobId));
    if (!res.ok || !res.data || !res.data.job) {
      ytState.vizPollTimer = window.setTimeout(() => pollVizJob(jobId), 2500);
      return;
    }
    const job = res.data.job;
    renderVizJob(job);

    if (job.status === "READY") {
      setVizButtonsBusy(false);
      App.orbAction("success", "boom", "Music video ready!");
      App.toast("Awesome! Your MP4 visualizer is ready!", "success");
      renderVizResult(job);
      if (App.modules.studio && App.modules.studio.loadVault) {
        await App.modules.studio.loadVault();
      }
      loadProjects();
      return;
    }
    if (job.status === "FAILED") {
      setVizButtonsBusy(false);
      return;
    }
    ytState.vizPollTimer = window.setTimeout(() => pollVizJob(jobId), 2000);
  }

  async function startVisualizer(aspect) {
    const songSel = document.getElementById("vizSongSelect");
    const coverSel = document.getElementById("vizCoverSelect");
    const songId = String((songSel && songSel.value) || "").trim();
    const coverId = String((coverSel && coverSel.value) || "").trim();

    if (!songId) {
      App.toast("Make a song in Song Lab first, then turn it into a video here!", "warn");
      return;
    }

    ytState.vizAspect = aspect === "9:16" ? "9:16" : "16:9";
    updateVizPreviewFrame();
    setVizButtonsBusy(true);

    const resEl = document.getElementById("vizResultStage");
    if (resEl) resEl.classList.add("hidden");

    const body = { aspect: ytState.vizAspect, mode: ytState.vizMode };
    if (coverId) body.cover_item_id = coverId;

    App.orbAction("acting", "whirl", "Making video...");
    const res = await App.api("/api/aux/vault/" + encodeURIComponent(songId) + "/visualizer", {
      method: "POST",
      body,
    });

    if (res.ok && res.data && res.data.job) {
      renderVizJob(res.data.job);
      pollVizJob(res.data.job.id);
    } else {
      setVizButtonsBusy(false);
      const errMsg = (res.data && (res.data.message || res.data.error)) || "Could not start the video maker right now.";
      App.toast(errMsg, "error");
    }
  }

  async function resumeActiveYoutubeJobs() {
    const res = await App.api("/api/aux/studio/jobs");
    if (!res.ok || !res.data || !Array.isArray(res.data.jobs)) return;
    const activeViz = res.data.jobs.find((j) =>
      (j.kind === "visualizer_16x9" || j.kind === "visualizer_9x16") &&
      ["QUEUED", "WAKING_GPU", "GENERATING", "MASTERING"].indexOf(j.status) !== -1
    );
    if (activeViz) {
      setVizButtonsBusy(true);
      renderVizJob(activeViz);
      pollVizJob(activeViz.id);
    }
  }

  /* ========================
     R3-A: SERIES CONTINUITY DRAWER (100% textContent / createElement)
     ======================== */
  async function loadContinuity() {
    const res = await App.api("/api/aux/youtube/continuity");
    if (!res.ok || !res.data) return;
    ytState.continuityFacts = Array.isArray(res.data.facts) ? res.data.facts : [];
    renderContinuityList();
  }

  function renderContinuityList() {
    const list = document.getElementById("ytContinuityList");
    const badge = document.getElementById("ytContinuityBadge");
    if (!list) return;

    const facts = ytState.continuityFacts;
    const includedCount = facts.filter((f) => !ytState.excludedFactIds.has(f.id)).length;
    if (badge) {
      badge.textContent = includedCount + " of " + facts.length + " included";
    }

    list.textContent = "";
    if (!facts.length) {
      const empty = document.createElement("p");
      empty.className = "helper-note";
      empty.textContent = "No past episode notes saved yet. Add YouTube memories in MyCraft & Brain or finish a video plan to build series continuity!";
      list.appendChild(empty);
      return;
    }

    facts.forEach((fact) => {
      const excluded = ytState.excludedFactIds.has(fact.id);
      const row = document.createElement("div");
      row.className = "continuity-item" + (excluded ? " is-excluded" : "");
      row.setAttribute("data-continuity-id", String(fact.id || ""));

      const copy = document.createElement("div");
      copy.className = "continuity-copy";

      const epBadge = document.createElement("span");
      epBadge.className = "status-pill status-purple yt-fact-badge";
      epBadge.textContent = String(fact.source_episode || "YouTube Channel");

      const stmt = document.createElement("p");
      stmt.className = "memory-statement";
      stmt.textContent = String(fact.statement || "");

      copy.appendChild(epBadge);
      copy.appendChild(stmt);

      const actions = document.createElement("div");
      actions.className = "continuity-actions";

      const toggleBtn = document.createElement("button");
      toggleBtn.type = "button";
      toggleBtn.className = "btn btn-sm " + (excluded ? "btn-ghost" : "btn-teal");
      toggleBtn.textContent = excluded ? "Excluded" : "Included";
      toggleBtn.setAttribute("aria-pressed", excluded ? "false" : "true");
      toggleBtn.addEventListener("click", () => {
        if (ytState.excludedFactIds.has(fact.id)) {
          ytState.excludedFactIds.delete(fact.id);
        } else {
          ytState.excludedFactIds.add(fact.id);
        }
        renderContinuityList();
      });
      actions.appendChild(toggleBtn);

      const fid = String(fact.id || "");
      const canForget = fact.can_forget !== false && !fid.startsWith("proj_");
      if (canForget && fid) {
        const forgetBtn = document.createElement("button");
        forgetBtn.type = "button";
        forgetBtn.className = "btn btn-danger btn-sm";
        forgetBtn.setAttribute("data-forget-continuity", fid);
        forgetBtn.textContent = "Forget";
        forgetBtn.addEventListener("click", () => forgetPinnedIdea(fid));
        actions.appendChild(forgetBtn);
      }

      row.appendChild(copy);
      row.appendChild(actions);
      list.appendChild(row);
    });
  }

  async function handlePinIdea(e) {
    e.preventDefault();
    const textEl = document.getElementById("pinIdeaInput");
    const tagEl = document.getElementById("pinEpisodeTagInput");
    const btn = document.getElementById("pinIdeaBtn");
    const text = String((textEl && textEl.value) || "").trim();
    const episodeTag = String((tagEl && tagEl.value) || "").trim();

    if (!text) {
      App.toast("Type a series fact or episode idea to pin first!", "warn");
      return;
    }

    if (btn) {
      btn.disabled = true;
      btn.textContent = "Pinning...";
    }

    const body = { text };
    if (episodeTag) body.episode_tag = episodeTag;

    const res = await App.api("/api/aux/youtube/pin-idea", {
      method: "POST",
      body,
    });

    if (btn) {
      btn.disabled = false;
      btn.textContent = "Pin to Series Memory";
    }

    if (res.ok && res.data) {
      if (textEl) textEl.value = "";
      if (tagEl) tagEl.value = "";
      if (res.data.duplicate) {
        App.toast("Already pinned in your series memory!", "info");
      } else {
        App.orbAction("success", "spark", "Pinned to Series!");
        App.toast("Pinned to Series Memory!", "success");
      }
      loadContinuity();
      if (App.modules.world && App.modules.world.loadMemory) {
        App.modules.world.loadMemory();
      }
    } else {
      const errMsg = (res.data && (res.data.message || res.data.error)) || "Could not pin that idea right now.";
      App.toast(errMsg, "error");
    }
  }

  async function forgetPinnedIdea(factId) {
    if (!factId) return;
    if (!window.confirm("Forget this episode note?")) return;
    const res = await App.api("/api/aux/youtube/pin-idea/" + encodeURIComponent(factId) + "?confirm=true", {
      method: "DELETE",
    });
    if (res.ok) {
      ytState.excludedFactIds.delete(factId);
      App.toast("Episode note forgotten!", "info");
      loadContinuity();
      if (App.modules.world && App.modules.world.loadMemory) {
        App.modules.world.loadMemory();
      }
    } else {
      App.toast((res.data && (res.data.message || res.data.error)) || "Could not forget that note right now.", "error");
    }
  }

  function mountCitedFacts(listRoot) {
    if (!listRoot) return;
    listRoot.querySelectorAll("[data-cited-mount]").forEach((mount) => {
      const projId = mount.getAttribute("data-cited-mount") || "";
      const cited = ytState.lastCitedFacts[projId];
      mount.textContent = "";
      if (!Array.isArray(cited) || !cited.length) return;

      const label = document.createElement("span");
      label.className = "plan-label";
      label.textContent = "Cited From Past Episodes";
      mount.appendChild(label);

      const strip = document.createElement("div");
      strip.className = "cited-facts-strip";
      cited.forEach((f) => {
        const chip = document.createElement("div");
        chip.className = "cited-fact-chip";
        const src = document.createElement("strong");
        src.textContent = String(f.source_episode || "Past Episode") + ": ";
        const txt = document.createTextNode(String(f.statement || ""));
        chip.appendChild(src);
        chip.appendChild(txt);
        strip.appendChild(chip);
      });
      mount.appendChild(strip);
    });
  }

  /* ========================
     YOUTUBE PROJECTS
     ======================== */
  async function loadProjects() {
    const res = await App.api("/api/aux/youtube/projects");
    if (!res.ok || !res.data) return;

    const projects = Array.isArray(res.data.projects) ? res.data.projects : [];
    App.state.projects = projects;
    App.syncProjectSelects();
    if (App.modules.studio && App.modules.studio.syncVaultProjectDropdowns) {
      App.modules.studio.syncVaultProjectDropdowns();
    }

    const badge = document.getElementById("ytCountBadge");
    if (badge) {
      badge.textContent = projects.length + (projects.length === 1 ? " video" : " videos");
    }

    renderProjects(projects);
  }

  function renderProjects(projects) {
    const list = document.getElementById("ytProjectsList");
    if (!list) return;
    list.classList.toggle("is-single-project", projects.length === 1);

    if (!projects.length) {
      list.innerHTML =
        '<div class="empty-state">' +
        '<h3 class="empty-title">Ready to plan your next awesome YouTube video?</h3>' +
        '<p class="muted-copy">Track your video from Idea to Posted, get hook scripts and shot lists, link songs and thumbnails, and download your Full Video Kit!</p>' +
        '<div class="empty-actions">' +
        '<button type="button" class="btn btn-primary" id="emptyNewVideoBtn">+ Start My First Video Idea</button>' +
        "</div>" +
        "</div>";
      const emptyBtn = document.getElementById("emptyNewVideoBtn");
      if (emptyBtn) {
        emptyBtn.addEventListener("click", () => {
          openYtTool("newVideoForm", { forceOpen: true });
          const inp = document.getElementById("newVideoTitle");
          if (inp) inp.focus();
        });
      }
      return;
    }

    list.innerHTML = projects.map((proj) => {
      const status = String(proj.status || "idea").toLowerCase();
      const pipelineHtml = STAGES.map((st) =>
        '<button type="button" class="stage-btn' + (status === st.id ? " is-current" : "") + '" data-proj-stage="' + App.esc(proj.id) + '" data-stage-val="' + st.id + '">' +
        App.esc(st.label) +
        "</button>"
      ).join("");

      const linked = Array.isArray(proj.linked_items) ? proj.linked_items : [];
      const linkedIds = new Set(linked.map((x) => x.id));
      const availableVault = App.state.vaultItems.filter((v) => !linkedIds.has(v.id));

      const linkedHtml = linked.length
        ? '<div class="linked-chip-list">' +
          linked.map((item) =>
            '<span class="linked-chip">' +
            "<span>" + App.esc(item.title || item.id) + "</span>" +
            '<button type="button" class="linked-unlink-btn" data-unlink-item="' + App.esc(item.id) + '" aria-label="Unlink ' + App.esc(item.title || "item") + '">x</button>' +
            "</span>"
          ).join("") +
          "</div>"
        : '<p class="helper-note">No songs or thumbnails linked yet.</p>';

      const vaultPickerHtml = availableVault.length
        ? '<div class="input-action-row">' +
          '<select class="select-input" data-link-picker="' + App.esc(proj.id) + '" aria-label="Pick Vault item to link">' +
          '<option value="">Link a song, SFX, or thumbnail from Vault...</option>' +
          availableVault.map((v) => '<option value="' + App.esc(v.id) + '">' + App.esc(v.title || v.id) + "</option>").join("") +
          "</select>" +
          '<button type="button" class="btn btn-ghost btn-sm" data-link-apply="' + App.esc(proj.id) + '">Link</button>' +
          "</div>"
        : "";

      const extraPlan = ytState.lastPlans[proj.id] || {};
      const titleIdeas = Array.isArray(proj.title_ideas) && proj.title_ideas.length
        ? proj.title_ideas
        : (Array.isArray(extraPlan.title_ideas) ? extraPlan.title_ideas : []);
      const hook = proj.hook || extraPlan.hook_15s || "";
      const shots = Array.isArray(proj.shots) && proj.shots.length
        ? proj.shots
        : (Array.isArray(extraPlan.shot_checklist) ? extraPlan.shot_checklist : []);
      const chapters = Array.isArray(proj.chapters) && proj.chapters.length
        ? proj.chapters
        : (Array.isArray(extraPlan.chapters) ? extraPlan.chapters : []);

      let planHtml = "";
      if (titleIdeas.length || hook || shots.length || chapters.length) {
        planHtml =
          '<div class="plan-box">' +
          (hook
            ? '<div><span class="plan-label">15-Second Hook Script</span><p class="hook-quote">' + App.esc(hook) + "</p></div>"
            : "") +
          (titleIdeas.length
            ? '<div><span class="plan-label">Title Ideas</span><ul class="title-idea-list">' +
              titleIdeas.map((t) =>
                '<li class="title-idea-item"><span>' + App.esc(t) + "</span>" +
                '<button type="button" class="btn btn-ghost btn-sm" data-use-title="' + App.esc(proj.id) + '" data-title-val="' + App.esc(t) + '">Use Title</button></li>'
              ).join("") +
              "</ul></div>"
            : "") +
          (shots.length
            ? '<div><span class="plan-label">Shot Checklist</span><ul class="shot-list">' +
              shots.map((s) => '<li class="shot-item"><span>[ ]</span><span>' + App.esc(s) + "</span></li>").join("") +
              "</ul></div>"
            : "") +
          (chapters.length
            ? '<div><span class="plan-label">Chapters</span><p class="helper-note">' + App.esc(chapters.join(" | ")) + "</p></div>"
            : "") +
          '<div data-cited-mount="' + App.esc(proj.id) + '"></div>' +
          '<div class="vault-actions-row">' +
          (extraPlan.thumbnail_prompt
            ? '<button type="button" class="btn btn-teal btn-sm" data-plan-thumb="' + App.esc(proj.id) + '">Paint Thumbnail From Plan</button>'
            : "") +
          (extraPlan.music_vibe
            ? '<button type="button" class="btn btn-primary btn-sm" data-plan-music="' + App.esc(proj.id) + '">Make Music From Plan</button>'
            : "") +
          "</div>" +
          "</div>";
      }

      const kitUrl = App.safeUrl(proj.kit_url || ("/api/aux/youtube/projects/" + encodeURIComponent(proj.id) + "/kit.zip"));
      const safeName = String(proj.title || "video-kit").replace(/[^a-zA-Z0-9_-]+/g, "-").slice(0, 48) || "video-kit";
      const armed = ytState.deleteArmedId === proj.id;

      const linkedAudio = linked.find((x) => {
        const full = App.state.vaultItems.find((v) => v.id === x.id);
        return isActiveAudioItem(full);
      });
      const linkedThumb = linked.find((x) => {
        const full = App.state.vaultItems.find((v) => v.id === x.id);
        return isYoutubeThumbnailItem(full);
      });
      const vizQuickBtns = linkedAudio
        ? '<button type="button" class="btn btn-teal btn-sm" data-open-viz="' + App.esc(linkedAudio.id) + '" data-open-viz-cover="' + App.esc(linkedThumb ? linkedThumb.id : "") + '" data-open-viz-aspect="16:9">Make 16:9 Video</button>' +
          '<button type="button" class="btn btn-ghost btn-sm" data-open-viz="' + App.esc(linkedAudio.id) + '" data-open-viz-cover="' + App.esc(linkedThumb ? linkedThumb.id : "") + '" data-open-viz-aspect="9:16">Make 9:16 Short</button>'
        : "";

      const detailsOpen = Boolean(ytState.projectDetailsOpen[proj.id]);
      const readinessStatus = computeDropKitReadiness(proj);
      const nextStep = getNextDropKitStep(readinessStatus);
      const primaryCtaHtml = nextStep
        ? '<button type="button" class="btn btn-make btn-make-sm" data-finish-video="' + App.esc(proj.id) + '" data-next-step="' + App.esc(nextStep) + '">Finish This Video</button>'
        : '<button type="button" class="btn btn-make btn-make-sm" data-drop-kit="' + App.esc(proj.id) + '">Download Drop Kit (.zip)</button>';

      return (
        '<article class="card yt-card" data-proj-id="' + App.esc(proj.id) + '">' +
        '<div class="card-head-row">' +
        '<div><h3 class="vault-title">' + App.esc(proj.title || "Untitled Video") + "</h3>" +
        (proj.topic ? '<p class="muted-copy">' + App.esc(proj.topic) + "</p>" : "") +
        "</div>" +
        "</div>" +
        '<div class="stage-pipeline" role="group" aria-label="Video stage">' + pipelineHtml + "</div>" +
        '<div class="readiness-mount" data-readiness-mount="' + App.esc(proj.id) + '"></div>' +
        '<div class="yt-attached-mount hidden" data-yt-attached-mount="' + App.esc(proj.id) + '"></div>' +
        '<div class="yt-feed-preview-mount" data-yt-feed-preview-mount="' + App.esc(proj.id) + '"></div>' +
        '<div class="vault-primary-actions">' +
        primaryCtaHtml +
        '<button type="button" class="btn btn-ghost btn-sm" data-proj-details="' + App.esc(proj.id) + '" aria-expanded="' + (detailsOpen ? "true" : "false") + '">' +
        (detailsOpen ? "Hide Details" : "Details") +
        "</button>" +
        "</div>" +
        '<div class="drop-kit-stage hidden" data-drop-kit-stage="' + App.esc(proj.id) + '" aria-live="polite"></div>' +
        '<div class="yt-upload-mount" data-yt-upload-mount="' + App.esc(proj.id) + '"></div>' +
        '<div class="yt-details-drawer' + (detailsOpen ? "" : " hidden") + '" data-proj-details-panel="' + App.esc(proj.id) + '">' +
        '<div class="vault-actions-row">' +
        '<button type="button" class="btn btn-teal btn-sm" data-plan-proj="' + App.esc(proj.id) + '">Help Me Plan This Video</button>' +
        (nextStep ? '<button type="button" class="btn btn-ghost btn-sm" data-drop-kit="' + App.esc(proj.id) + '">Download Drop Kit (.zip)</button>' : "") +
        "</div>" +
        planHtml +
        '<div class="drop-kit-preview-mount" data-drop-preview-mount="' + App.esc(proj.id) + '"></div>' +
        '<div class="linked-assets">' +
        '<span class="plan-label">Linked Vault Files</span>' +
        linkedHtml +
        vaultPickerHtml +
        "</div>" +
        '<div class="chapters-mount" data-chapters-mount="' + App.esc(proj.id) + '"></div>' +
        '<div class="desc-mount" data-desc-mount="' + App.esc(proj.id) + '"></div>' +
        '<div class="vault-actions-row">' +
        '<button type="button" class="btn btn-ghost btn-sm" data-dl-url="' + App.esc(kitUrl) + '" data-dl-name="' + App.esc(safeName + "-kit.zip") + '">Download Full Video Kit (.zip)</button>' +
        vizQuickBtns +
        "</div>" +
        '<div class="vault-danger-zone">' +
        '<span class="helper-note">' + (armed ? "Tap again to permanently remove this video project." : "Remove video project") + "</span>" +
        '<button type="button" class="btn btn-danger btn-sm" data-delete-proj="' + App.esc(proj.id) + '">' +
        (armed ? "Tap Again to Delete" : "Delete") +
        "</button>" +
        "</div>" +
        "</div>" +
        "</article>"
      );
    }).join("");
    mountCitedFacts(list);
    mountReadinessStrips(list);
    mountAttachedVideoBars(list);
    mountYoutubeFeedPreviews(list);
    mountDropKitPreviews(list);
    mountChaptersBuilders(list);
    mountDescriptionBuilders(list);
    mountYoutubeUploadDrawers(list);
    Object.keys(ytState.dropKits).forEach((pid) => renderDropKitStage(pid));
  }

  /* ========================
     R41: YOUTUBE HOME-FEED & SHORTS WATCH-CARD PREVIEW (Pure DOM textContent)
     ======================== */
  function formatFeedDuration(secs) {
    const n = Number(secs);
    if (!Number.isFinite(n) || n <= 0) return "";
    const total = Math.max(1, Math.round(n));
    const mins = Math.floor(total / 60);
    const rem = total % 60;
    return mins + ":" + (rem < 10 ? ("0" + rem) : String(rem));
  }

  function detectProjectShortMode(proj, attachedVideo) {
    if (attachedVideo) {
      const k = String(attachedVideo.kind || "").toLowerCase();
      const a = String(attachedVideo.aspect || "").toLowerCase();
      if (k === "visualizer_9x16" || a === "9:16") return true;
      if (/\b(9:16|short|shorts)\b/i.test(String(attachedVideo.title || ""))) return true;
    }
    if (proj && /\b(9:16|#shorts|short)\b/i.test(String(proj.title || ""))) return true;
    return false;
  }

  function resolveProjectCoverForPreview(proj, vaultMap) {
    const linked = Array.isArray(proj && proj.linked_items) ? proj.linked_items : [];
    let fallbackCover = null;
    for (let i = 0; i < linked.length; i += 1) {
      const full = vaultMap.get(linked[i] && linked[i].id);
      if (!full || !isYoutubeThumbnailItem(full)) continue;
      // Prefer stamped cover first!
      if (!isUnstampedCover(full)) return full;
      if (!fallbackCover) fallbackCover = full;
    }
    return fallbackCover;
  }

  function resolveProjectVideoForPreview(proj, vaultMap) {
    if (proj && proj.attached_video && typeof proj.attached_video === "object") {
      return proj.attached_video;
    }
    if (proj && proj.video_vault_id) {
      const v = vaultMap.get(String(proj.video_vault_id));
      if (v && isVaultItemActive(v)) return v;
    }
    const linked = Array.isArray(proj && proj.linked_items) ? proj.linked_items : [];
    for (let i = 0; i < linked.length; i += 1) {
      const full = vaultMap.get(linked[i] && linked[i].id);
      if (full && isActiveUploadableVideo(full)) return full;
    }
    return null;
  }

  function mountYoutubeFeedPreviews(listEl) {
    if (!listEl) return;
    const mounts = listEl.querySelectorAll("[data-yt-feed-preview-mount]");
    const vaultMap = new Map((Array.isArray(App.state.vaultItems) ? App.state.vaultItems : []).map((v) => [v.id, v]));

    mounts.forEach((mount) => {
      const projId = mount.getAttribute("data-yt-feed-preview-mount") || "";
      const proj = App.state.projects.find((p) => p.id === projId);
      mount.textContent = "";
      if (!proj) return;

      const isOpen = Boolean(ytState.feedPreviewOpen[projId]);
      const toggleRow = document.createElement("div");
      toggleRow.className = "vault-actions-row";

      const toggleBtn = document.createElement("button");
      toggleBtn.type = "button";
      toggleBtn.className = "btn btn-ghost btn-sm";
      toggleBtn.setAttribute("data-yt-feed-toggle", projId);
      toggleBtn.setAttribute("aria-expanded", isOpen ? "true" : "false");
      toggleBtn.textContent = isOpen ? "Hide YouTube Preview" : "Preview on YouTube";
      toggleBtn.addEventListener("click", () => {
        ytState.feedPreviewOpen[projId] = !ytState.feedPreviewOpen[projId];
        mountYoutubeFeedPreviews(listEl);
      });
      toggleRow.appendChild(toggleBtn);
      mount.appendChild(toggleRow);

      if (!isOpen) return;

      const coverItem = resolveProjectCoverForPreview(proj, vaultMap);
      const vidItem = resolveProjectVideoForPreview(proj, vaultMap);
      const autoShort = detectProjectShortMode(proj, vidItem);
      const mode = ytState.feedPreviewMode[projId] || (autoShort ? "short" : "home");
      const isShort = mode === "short";

      const wrap = document.createElement("div");
      wrap.className = "yt-feed-preview-wrap";
      wrap.setAttribute("data-yt-feed-panel", projId);

      // Mode switch bar: Home Feed (16:9) vs Shorts Shelf (9:16)
      const modeBar = document.createElement("div");
      modeBar.className = "yt-feed-mode-bar";
      const homeBtn = document.createElement("button");
      homeBtn.type = "button";
      homeBtn.className = "style-pill" + (!isShort ? " is-selected" : "");
      homeBtn.setAttribute("data-yt-feed-mode", "home");
      homeBtn.setAttribute("aria-pressed", !isShort ? "true" : "false");
      homeBtn.textContent = "16:9 Home Feed";
      homeBtn.addEventListener("click", () => {
        ytState.feedPreviewMode[projId] = "home";
        mountYoutubeFeedPreviews(listEl);
      });

      const shortBtn = document.createElement("button");
      shortBtn.type = "button";
      shortBtn.className = "style-pill" + (isShort ? " is-selected" : "");
      shortBtn.setAttribute("data-yt-feed-mode", "short");
      shortBtn.setAttribute("aria-pressed", isShort ? "true" : "false");
      shortBtn.textContent = "9:16 Shorts Shelf";
      shortBtn.addEventListener("click", () => {
        ytState.feedPreviewMode[projId] = "short";
        mountYoutubeFeedPreviews(listEl);
      });
      modeBar.appendChild(homeBtn);
      modeBar.appendChild(shortBtn);
      wrap.appendChild(modeBar);

      // Dark-mode YouTube watch card
      const card = document.createElement("div");
      card.className = "yt-feed-card" + (isShort ? " is-short" : "");

      const thumbStage = document.createElement("div");
      thumbStage.className = "yt-feed-thumb-stage" + (isShort ? " is-short" : "");

      if (coverItem) {
        const img = document.createElement("img");
        img.className = "yt-feed-thumb-img";
        img.alt = "YouTube cover preview";
        const coverUrl = (coverItem.urls && (coverItem.urls.png || coverItem.urls.stream)) ||
          ("/api/aux/vault/" + encodeURIComponent(coverItem.id) + "/download?fmt=png&inline=1");
        App.attachMediaFallback(img, coverUrl);
        thumbStage.appendChild(img);
      } else {
        const ph = document.createElement("div");
        ph.className = "yt-feed-thumb-placeholder";
        ph.textContent = "No cover linked yet - tap Make Cover!";
        thumbStage.appendChild(ph);
      }

      const durText = formatFeedDuration(vidItem && vidItem.duration_secs);
      if (isShort) {
        const shortTag = document.createElement("span");
        shortTag.className = "yt-feed-short-badge";
        shortTag.textContent = durText ? ("SHORTS " + durText) : "SHORTS";
        thumbStage.appendChild(shortTag);
      } else if (durText) {
        const durBadge = document.createElement("span");
        durBadge.className = "yt-feed-duration-badge";
        durBadge.textContent = durText;
        thumbStage.appendChild(durBadge);
      }
      card.appendChild(thumbStage);

      const meta = document.createElement("div");
      meta.className = "yt-feed-meta";

      const channelName = (ytState.oauth.channel_title && String(ytState.oauth.channel_title).trim()) || "Creator";
      const avatar = document.createElement("div");
      avatar.className = "yt-feed-avatar";
      avatar.setAttribute("aria-hidden", "true");
      avatar.textContent = channelName.slice(0, 1).toUpperCase() || "F";

      const copy = document.createElement("div");
      copy.className = "yt-feed-copy";

      const titleEl = document.createElement("div");
      titleEl.className = "yt-feed-title";
      titleEl.textContent = String(proj.title || "Untitled Video").replace(/[\u2014\u2013]/g, "-");

      const subEl = document.createElement("div");
      subEl.className = "yt-feed-sub";
      const chapCount = Array.isArray(proj.chapters) ? proj.chapters.filter(Boolean).length : 0;
      subEl.textContent = channelName + " - New Video" + (chapCount > 0 ? (" - " + chapCount + " chapters") : "");

      copy.appendChild(titleEl);
      copy.appendChild(subEl);
      meta.appendChild(avatar);
      meta.appendChild(copy);
      card.appendChild(meta);

      wrap.appendChild(card);
      mount.appendChild(wrap);
    });
  }

  /* ========================
     R36: ATTACHED VIDEO PILL + 1-TAP DETACH ON PROJECT CARDS (Pure DOM textContent)
     ======================== */
  function mountAttachedVideoBars(listEl) {
    if (!listEl) return;
    const mounts = listEl.querySelectorAll("[data-yt-attached-mount]");
    const vaultMap = new Map((Array.isArray(App.state.vaultItems) ? App.state.vaultItems : []).map((v) => [v.id, v]));

    mounts.forEach((mount) => {
      const projId = mount.getAttribute("data-yt-attached-mount") || "";
      const proj = App.state.projects.find((p) => p.id === projId);
      mount.textContent = "";
      if (!proj || !proj.video_vault_id) {
        mount.classList.add("hidden");
        return;
      }

      const vId = String(proj.video_vault_id);
      const attachedMeta = proj.attached_video && typeof proj.attached_video === "object"
        ? proj.attached_video
        : vaultMap.get(vId);
      const rawTitle = (attachedMeta && attachedMeta.title) ? String(attachedMeta.title) : "Edited Video (.mp4)";
      const safeTitle = rawTitle.replace(/[\u2014\u2013]/g, "-").trim().slice(0, 64) || "Edited Video (.mp4)";

      mount.classList.remove("hidden");
      const bar = document.createElement("div");
      bar.className = "yt-attached-bar";

      const info = document.createElement("div");
      info.className = "yt-attached-info";

      const pill = document.createElement("span");
      pill.className = "status-pill status-teal";
      pill.textContent = "Video Attached";

      const titleSpan = document.createElement("span");
      titleSpan.className = "yt-attached-title";
      titleSpan.textContent = safeTitle;

      info.appendChild(pill);
      info.appendChild(titleSpan);

      const detachBtn = document.createElement("button");
      detachBtn.type = "button";
      detachBtn.className = "btn btn-ghost btn-sm";
      detachBtn.setAttribute("data-detach-video", projId);
      detachBtn.textContent = "Detach";
      detachBtn.addEventListener("click", async () => {
        detachBtn.disabled = true;
        detachBtn.textContent = "Detaching...";
        const res = await App.api("/api/aux/youtube/projects/" + encodeURIComponent(projId) + "/detach-video", {
          method: "POST",
          body: {},
        });
        if (res.ok && res.data && res.data.ok) {
          App.toast("Video detached! Your MP4 is still safe in My Vault.", "info");
          await loadProjects();
        } else {
          detachBtn.disabled = false;
          detachBtn.textContent = "Detach";
          App.toast("Could not detach right now. Try again!", "warn");
        }
      });

      bar.appendChild(info);
      bar.appendChild(detachBtn);
      mount.appendChild(bar);
    });
  }

  /* ========================
     R32: CALM YOUTUBE OAUTH 2.0 CARD & DIRECT UPLOAD DRAWER (Pure DOM textContent)
     ======================== */
  function isActiveUploadableVideo(v) {
    if (!v || typeof v !== "object" || !isVaultItemActive(v)) return false;
    const cat = String(v.category || "").toLowerCase();
    const kind = String(v.kind || "").toLowerCase();
    if (cat === "video_clip" || cat === "video" || kind === "video_clip" || kind === "video" || kind === "visualizer_16x9" || kind === "visualizer_9x16") {
      return true;
    }
    const fmts = Array.isArray(v.formats) ? v.formats.map((f) => String(f || "").toLowerCase()) : [];
    return fmts.indexOf("mp4") !== -1;
  }

  function validateSafeYoutubeWatchUrl(raw) {
    const s = String(raw || "").trim();
    if (/^https:\/\/(www\.)?youtube\.com\/watch\?v=[A-Za-z0-9_-]{6,32}$/.test(s)) return s;
    if (/^https:\/\/youtu\.be\/[A-Za-z0-9_-]{6,32}$/.test(s)) return s;
    return "";
  }

  async function loadOauthStatus() {
    const res = await App.api("/api/aux/youtube/oauth/status", { allow401: true });
    if (res.ok && res.data) {
      ytState.oauth.loaded = true;
      ytState.oauth.configured = Boolean(res.data.configured);
      ytState.oauth.connected = Boolean(res.data.connected);
      ytState.oauth.allow_public = res.data.allow_public === true;
      ytState.oauth.channel_title = res.data.channel_title ? String(res.data.channel_title) : null;
      ytState.oauth.channel_handle = res.data.channel_handle ? String(res.data.channel_handle) : null;
      ytState.oauth.last_upload = res.data.last_upload && typeof res.data.last_upload === "object" ? res.data.last_upload : null;
    } else {
      ytState.oauth.loaded = true;
      ytState.oauth.configured = false;
      ytState.oauth.connected = false;
      ytState.oauth.allow_public = false;
      ytState.oauth.channel_title = null;
      ytState.oauth.channel_handle = null;
      ytState.oauth.last_upload = null;
    }
    renderOauthCard();
    const list = document.getElementById("ytProjectsList");
    if (list) mountYoutubeUploadDrawers(list);
  }

  async function startYoutubeOauthFlow() {
    if (ytState.oauth.busy) return;
    ytState.oauth.busy = true;
    renderOauthCard();
    const res = await App.api("/api/aux/youtube/oauth/start", {
      method: "POST",
      body: {},
    });
    ytState.oauth.busy = false;
    if (res.ok && res.data && typeof res.data.auth_url === "string") {
      try {
        const parsedAuth = new URL(res.data.auth_url);
        if (parsedAuth.origin === "https://accounts.google.com" && parsedAuth.pathname === "/o/oauth2/v2/auth") {
          window.location.assign(parsedAuth.toString());
          return;
        }
      } catch (_err) {}
    }
    renderOauthCard();
    const errCode = res.data && res.data.error ? String(res.data.error) : "";
    if (errCode === "youtube_not_configured" || res.status === 409) {
      App.toast("Parent setup is needed before connecting YouTube.", "info");
    } else {
      App.toast("Could not start YouTube sign-in right now. Try again in a moment!", "warn");
    }
  }

  async function disconnectYoutubeOauth() {
    if (ytState.oauth.busy) return;
    if (!ytState.oauth.disconnectArmed) {
      ytState.oauth.disconnectArmed = true;
      window.clearTimeout(ytState.oauth.disconnectTimer);
      ytState.oauth.disconnectTimer = window.setTimeout(() => {
        ytState.oauth.disconnectArmed = false;
        renderOauthCard();
      }, 4500);
      renderOauthCard();
      return;
    }
    ytState.oauth.disconnectArmed = false;
    window.clearTimeout(ytState.oauth.disconnectTimer);
    ytState.oauth.busy = true;
    renderOauthCard();
    const res = await App.api("/api/aux/youtube/oauth/disconnect", {
      method: "POST",
      body: {},
    });
    ytState.oauth.busy = false;
    if (res.ok) {
      ytState.oauth.connected = false;
      ytState.oauth.channel_title = null;
      ytState.oauth.channel_handle = null;
      ytState.oauth.last_upload = null;
      ytState.oauth.uploadOpen = {};
      App.toast("YouTube disconnected safely.", "info");
    } else {
      App.toast("Could not disconnect right now. Try again!", "warn");
    }
    renderOauthCard();
    const list = document.getElementById("ytProjectsList");
    if (list) mountYoutubeUploadDrawers(list);
  }

  function renderOauthCard() {
    const card = document.getElementById("ytOauthCard");
    if (!card) return;
    card.textContent = "";

    const st = ytState.oauth;
    const head = document.createElement("div");
    head.className = "yt-oauth-head";

    const titleWrap = document.createElement("div");
    titleWrap.className = "yt-oauth-title-wrap";

    const actions = document.createElement("div");
    actions.className = "yt-oauth-actions";

    if (!st.configured) {
      const title = document.createElement("span");
      title.className = "helper-note";
      title.textContent = "YouTube Direct Upload: 1-time parent setup";

      titleWrap.appendChild(title);

      const toggleBtn = document.createElement("button");
      toggleBtn.type = "button";
      toggleBtn.id = "ytParentSetupToggleBtn";
      toggleBtn.className = "btn btn-ghost btn-sm";
      toggleBtn.setAttribute("aria-expanded", st.setupOpen ? "true" : "false");
      toggleBtn.textContent = st.setupOpen ? "Hide Parent Steps" : "Parent Steps";
      toggleBtn.addEventListener("click", () => {
        st.setupOpen = !st.setupOpen;
        renderOauthCard();
      });
      actions.appendChild(toggleBtn);

      head.appendChild(titleWrap);
      head.appendChild(actions);
      card.appendChild(head);

      if (st.setupOpen) {
        const sub = document.createElement("p");
        sub.className = "helper-note";
        sub.textContent = "Direct uploads default to Private so Creator and Parent / Admin can review videos before publishing.";
        card.appendChild(sub);

        const list = document.createElement("ol");
        list.id = "ytParentChecklist";
        list.className = "yt-oauth-checklist";
        const steps = [
          "Enable YouTube Data API v3 in Google Cloud Console and create an OAuth 2.0 Web Client with redirect URI https://aux.example.test/api/aux/youtube/oauth/callback.",
          "Save client_id and client_secret in /etc/aux-studio/youtube_oauth.json (mode 0600) on the server, keeping allow_public set to false for Private/Unlisted uploads.",
          "Reload AUX and tap Connect YouTube Account to sign in with Creator's channel.",
        ];
        steps.forEach((txt) => {
          const li = document.createElement("li");
          li.textContent = txt;
          list.appendChild(li);
        });
        card.appendChild(list);
      }
      return;
    }

    if (!st.connected) {
      const title = document.createElement("h3");
      title.className = "card-title";
      title.textContent = "Connect YouTube";

      const pill = document.createElement("span");
      pill.className = "status-pill status-teal";
      pill.textContent = "Ready to Sign In";

      titleWrap.appendChild(title);
      titleWrap.appendChild(pill);

      const connBtn = document.createElement("button");
      connBtn.type = "button";
      connBtn.id = "ytOauthConnectBtn";
      connBtn.className = "btn btn-teal btn-sm";
      connBtn.disabled = st.busy;
      connBtn.textContent = st.busy ? "Opening Google..." : "Connect YouTube Account";
      connBtn.addEventListener("click", () => startYoutubeOauthFlow());
      actions.appendChild(connBtn);

      head.appendChild(titleWrap);
      head.appendChild(actions);
      card.appendChild(head);

      const sub = document.createElement("p");
      sub.className = "helper-note";
      sub.textContent = "Sign in to upload finished videos directly as Private or Unlisted.";
      card.appendChild(sub);
      return;
    }

    // Connected state
    const pill = document.createElement("span");
    pill.id = "ytConnectedPill";
    pill.className = "status-pill status-teal";
    pill.textContent = "YouTube Connected";
    titleWrap.appendChild(pill);

    const chTitle = document.createElement("strong");
    chTitle.className = "vault-title";
    const chLabel = st.channel_title
      ? (st.channel_handle ? (st.channel_title + " (" + st.channel_handle + ")") : st.channel_title)
      : "Channel ready for uploads";
    chTitle.textContent = chLabel;
    titleWrap.appendChild(chTitle);

    const privPill = document.createElement("span");
    privPill.className = "status-pill status-purple";
    privPill.textContent = st.allow_public ? "Private / Unlisted / Public" : "Private & Unlisted Only";
    titleWrap.appendChild(privPill);

    const discBtn = document.createElement("button");
    discBtn.type = "button";
    discBtn.id = "ytOauthDisconnectBtn";
    discBtn.className = st.disconnectArmed ? "btn btn-danger btn-sm" : "btn btn-ghost btn-sm";
    discBtn.disabled = st.busy;
    discBtn.textContent = st.busy
      ? "Disconnecting..."
      : (st.disconnectArmed ? "Tap Again to Disconnect" : "Disconnect");
    discBtn.addEventListener("click", () => disconnectYoutubeOauth());
    actions.appendChild(discBtn);

    head.appendChild(titleWrap);
    head.appendChild(actions);
    card.appendChild(head);

    if (st.last_upload && st.last_upload.title) {
      const lu = st.last_upload;
      const note = document.createElement("p");
      note.className = "helper-note";
      note.textContent = "Last upload: " + String(lu.title) + " (" + String(lu.privacy_status || "private") + ")";
      card.appendChild(note);
    }
  }

  function mountYoutubeUploadDrawers(listEl) {
    if (!listEl) return;
    const mounts = listEl.querySelectorAll("[data-yt-upload-mount]");
    const st = ytState.oauth;
    const sortFn = typeof App.sortPinnedFirst === "function" ? App.sortPinnedFirst : (x) => x;
    const allVault = Array.isArray(App.state.vaultItems) ? App.state.vaultItems : [];
    const videos = sortFn(allVault.filter(isActiveUploadableVideo));
    const covers = sortFn(allVault.filter(isYoutubeThumbnailItem));

    mounts.forEach((mount) => {
      const projId = mount.getAttribute("data-yt-upload-mount") || "";
      const proj = App.state.projects.find((p) => p.id === projId);
      mount.textContent = "";
      if (!proj) return;

      const isOpen = Boolean(st.uploadOpen[projId]);
      const toggleRow = document.createElement("div");
      toggleRow.className = "vault-actions-row";
      const openBtn = document.createElement("button");
      openBtn.type = "button";
      openBtn.className = "btn btn-teal btn-sm yt-upload-open-btn";
      openBtn.setAttribute("data-yt-upload-toggle", projId);
      openBtn.setAttribute("aria-expanded", isOpen ? "true" : "false");
      openBtn.textContent = isOpen
        ? "Hide Upload Drawer"
        : (st.connected ? "Upload to YouTube" : "Upload & Share Pack");
      openBtn.addEventListener("click", () => {
        st.uploadOpen[projId] = !st.uploadOpen[projId];
        mountYoutubeUploadDrawers(listEl);
      });
      toggleRow.appendChild(openBtn);
      mount.appendChild(toggleRow);

      if (!isOpen) return;

      const drawer = document.createElement("div");
      drawer.className = "yt-upload-drawer";
      drawer.setAttribute("data-yt-upload-drawer", projId);

      const draft = st.uploadDraft[projId] || {};
      const linked = Array.isArray(proj.linked_items) ? proj.linked_items : [];
      const linkedVideo = linked.find((x) => videos.some((v) => v.id === x.id));
      const linkedCover = linked.find((x) => covers.some((c) => c.id === x.id));

      const grid = document.createElement("div");
      grid.className = "yt-upload-grid";
      const previewCol = document.createElement("div");
      previewCol.className = "yt-upload-preview-col";
      const formCol = document.createElement("div");
      formCol.className = "yt-upload-form-col";
      grid.appendChild(previewCol);
      grid.appendChild(formCol);
      drawer.appendChild(grid);

      // Compute initial selections
      const chosenVidInit = draft.video_vault_id || proj.video_vault_id || (linkedVideo ? linkedVideo.id : (videos.length ? videos[0].id : ""));
      const validVidInit = videos.some((v) => v.id === chosenVidInit) ? chosenVidInit : (videos.length ? videos[0].id : "");
      const chosenCovInit = draft.cover_vault_id !== undefined ? draft.cover_vault_id : (linkedCover ? linkedCover.id : "");
      const validCovInit = (chosenCovInit && covers.some((c) => c.id === chosenCovInit)) ? chosenCovInit : "";

      const savedChapters = Array.isArray(proj.chapters)
        ? proj.chapters.map((c) => String(c || "").trim()).filter(Boolean)
        : [];
      const chaptersBlock = savedChapters.length ? ("Chapters:\n" + savedChapters.join("\n")) : "";

      // Preview Card (Left Desktop / Top Mobile)
      const prevCard = document.createElement("div");
      prevCard.className = "yt-up-preview-card";
      const thumbWrap = document.createElement("div");
      thumbWrap.className = "yt-up-thumb-wrap";
      prevCard.appendChild(thumbWrap);
      const prevMeta = document.createElement("div");
      prevMeta.className = "yt-up-prev-meta";
      const prevTitleEl = document.createElement("strong");
      prevTitleEl.className = "yt-up-prev-title";
      const prevVidEl = document.createElement("span");
      prevVidEl.className = "helper-note";
      prevMeta.appendChild(prevTitleEl);
      prevMeta.appendChild(prevVidEl);
      prevCard.appendChild(prevMeta);
      previewCol.appendChild(prevCard);

      // 4-Chip Readiness Row
      const readyRow = document.createElement("div");
      readyRow.className = "yt-up-ready-row";
      const mkChip = (label) => {
        const s = document.createElement("span");
        s.className = "yt-up-chip";
        s.textContent = label;
        readyRow.appendChild(s);
        return s;
      };
      const chipVid = mkChip("Video");
      const chipTitle = mkChip("Title");
      const chipCover = mkChip("Cover");
      const chipChaps = mkChip("Chapters");
      previewCol.appendChild(readyRow);

      // Privacy Segmented Pills (Private default; Public locked unless allow_public === true)
      const privGroup = document.createElement("div");
      privGroup.className = "field-group";
      const privLbl = document.createElement("span");
      privLbl.className = "field-label-sm";
      privLbl.textContent = "Privacy Setting";
      privGroup.appendChild(privLbl);

      const savedPriv = draft.privacy_status || "private";
      let currentPriv = (savedPriv === "public" && !st.allow_public) ? "private" : savedPriv;
      const privGrid = document.createElement("div");
      privGrid.className = "yt-priv-pills";
      privGrid.setAttribute("role", "group");
      privGrid.setAttribute("aria-label", "Privacy setting");

      const privOpts = [
        { val: "private", label: "Private (Safe)", locked: false },
        { val: "unlisted", label: "Unlisted", locked: false },
        { val: "public", label: st.allow_public ? "Public" : "Public (Locked)", locked: st.allow_public !== true },
      ];
      const privButtons = [];
      const syncPrivPills = () => {
        privButtons.forEach((entry) => {
          const active = entry.val === currentPriv;
          entry.btn.classList.toggle("is-active", active);
          entry.btn.setAttribute("aria-pressed", active ? "true" : "false");
        });
      };
      privOpts.forEach((po) => {
        const b = document.createElement("button");
        b.type = "button";
        b.className = "yt-priv-pill" + (po.val === currentPriv ? " is-active" : "");
        b.setAttribute("data-yt-up-privacy-pill", po.val);
        b.setAttribute("aria-pressed", po.val === currentPriv ? "true" : "false");
        b.disabled = po.locked;
        b.textContent = po.label;
        b.addEventListener("click", () => {
          if (po.locked) return;
          currentPriv = po.val;
          st.uploadDraft[projId] = Object.assign({}, st.uploadDraft[projId], { privacy_status: currentPriv });
          syncPrivPills();
        });
        privButtons.push({ val: po.val, btn: b });
        privGrid.appendChild(b);
      });
      privGroup.appendChild(privGrid);
      if (!st.allow_public) {
        const lockNote = document.createElement("p");
        lockNote.className = "helper-note";
        lockNote.textContent = "Public stays locked until Parent / Admin turns on allow_public in parent setup.";
        privGroup.appendChild(lockNote);
      }
      previewCol.appendChild(privGroup);

      // 1. Video MP4 Picker (Right Desktop / Below Mobile)
      const vidGroup = document.createElement("div");
      vidGroup.className = "field-group";
      const vidLbl = document.createElement("label");
      vidLbl.className = "field-label-sm";
      const vidSelId = "ytUpVid_" + projId.replace(/[^a-zA-Z0-9_-]/g, "");
      vidLbl.setAttribute("for", vidSelId);
      vidLbl.textContent = "Video File from My Vault (.mp4)";
      const vidSel = document.createElement("select");
      vidSel.id = vidSelId;
      vidSel.className = "select-input yt-up-input";
      vidSel.setAttribute("data-yt-up-video", projId);
      if (!videos.length) {
        const opt = document.createElement("option");
        opt.value = "";
        opt.textContent = "Build a video in Video Editor first...";
        vidSel.appendChild(opt);
      } else {
        videos.forEach((v) => {
          const opt = document.createElement("option");
          opt.value = v.id;
          opt.textContent = (v.pinned === true ? "(Pinned) " : "") + (v.title || v.id);
          vidSel.appendChild(opt);
        });
        if (validVidInit) vidSel.value = validVidInit;
      }
      vidGroup.appendChild(vidLbl);
      vidGroup.appendChild(vidSel);
      if (!videos.length) {
        const openEdBtn = document.createElement("button");
        openEdBtn.type = "button";
        openEdBtn.className = "btn btn-ghost btn-sm yt-up-open-editor-btn";
        openEdBtn.textContent = "Open Video Editor";
        openEdBtn.addEventListener("click", () => {
          if (App.setTab) App.setTab("clips");
        });
        vidGroup.appendChild(openEdBtn);
      }
      formCol.appendChild(vidGroup);

      // 2. Title + live X / 100 counter
      const titleGroup = document.createElement("div");
      titleGroup.className = "field-group";
      const titleHead = document.createElement("div");
      titleHead.className = "yt-up-label-row";
      const titleLbl = document.createElement("label");
      titleLbl.className = "field-label-sm";
      const titleId = "ytUpTitle_" + projId.replace(/[^a-zA-Z0-9_-]/g, "");
      titleLbl.setAttribute("for", titleId);
      titleLbl.textContent = "YouTube Video Title";
      const titleCount = document.createElement("span");
      titleCount.className = "yt-up-counter";
      titleHead.appendChild(titleLbl);
      titleHead.appendChild(titleCount);
      const titleInp = document.createElement("input");
      titleInp.id = titleId;
      titleInp.className = "text-input yt-up-input";
      titleInp.type = "text";
      titleInp.maxLength = 100;
      titleInp.value = draft.title !== undefined ? draft.title : String(proj.title || "");
      titleInp.setAttribute("data-yt-up-title", projId);
      titleGroup.appendChild(titleHead);
      titleGroup.appendChild(titleInp);
      formCol.appendChild(titleGroup);

      // 3. Description & Chapters + live X / 5000 counter + non-clobbering Sync Chapters
      const descGroup = document.createElement("div");
      descGroup.className = "field-group";
      const descHead = document.createElement("div");
      descHead.className = "yt-up-label-row";
      const descLbl = document.createElement("label");
      descLbl.className = "field-label-sm";
      const descId = "ytUpDesc_" + projId.replace(/[^a-zA-Z0-9_-]/g, "");
      descLbl.setAttribute("for", descId);
      descLbl.textContent = "Description & Chapters";
      const descCount = document.createElement("span");
      descCount.className = "yt-up-counter";
      descHead.appendChild(descLbl);
      descHead.appendChild(descCount);
      const descArea = document.createElement("textarea");
      descArea.id = descId;
      descArea.className = "text-area yt-up-input";
      descArea.rows = 4;
      descArea.maxLength = 5000;

      const builtDescObj = typeof buildYoutubeDescription === "function" ? buildYoutubeDescription(proj) : null;
      const defaultDesc = (builtDescObj && typeof builtDescObj.text === "string")
        ? builtDescObj.text
        : String(proj.topic || "");
      const hasManualEdit = Boolean(draft.descriptionEdited);
      let initialDesc = defaultDesc;
      if (hasManualEdit && draft.description !== undefined) {
        initialDesc = String(draft.description);
      } else if (draft.description !== undefined && !savedChapters.length) {
        initialDesc = String(draft.description);
      } else if (savedChapters.length && !hasManualEdit) {
        initialDesc = defaultDesc;
        if (chaptersBlock && initialDesc.indexOf(savedChapters[0]) === -1) {
          initialDesc = (initialDesc ? (initialDesc.trim() + "\n\n") : "") + chaptersBlock;
        }
        st.uploadDraft[projId] = Object.assign({}, draft, { description: initialDesc, descriptionEdited: false });
      }
      descArea.value = initialDesc;
      descArea.setAttribute("data-yt-up-desc", projId);
      descGroup.appendChild(descHead);
      descGroup.appendChild(descArea);

      const missingAnyChapter = savedChapters.length > 0 && savedChapters.some((ch) => descArea.value.indexOf(ch) === -1);
      if (missingAnyChapter) {
        const syncRow = document.createElement("div");
        syncRow.className = "yt-sync-chapters-row";
        const syncHint = document.createElement("span");
        syncHint.className = "helper-note";
        syncHint.textContent = "Saved chapters (" + savedChapters.length + ") are ready to add.";
        const syncBtn = document.createElement("button");
        syncBtn.type = "button";
        syncBtn.className = "btn btn-ghost btn-sm";
        syncBtn.setAttribute("data-yt-sync-chapters", projId);
        syncBtn.textContent = "Sync Chapters";
        syncBtn.addEventListener("click", () => {
          const cur = String(descArea.value || "").trim();
          const merged = (cur ? (cur + "\n\n") : "") + chaptersBlock;
          descArea.value = merged.slice(0, 5000);
          st.uploadDraft[projId] = Object.assign({}, st.uploadDraft[projId], {
            description: descArea.value,
            descriptionEdited: true,
          });
          App.toast("Synced " + savedChapters.length + " chapters into description!", "success");
          mountYoutubeUploadDrawers(listEl);
        });
        syncRow.appendChild(syncHint);
        syncRow.appendChild(syncBtn);
        descGroup.appendChild(syncRow);
      }
      formCol.appendChild(descGroup);

      // 4. Optional Cover Thumbnail Picker
      const covGroup = document.createElement("div");
      covGroup.className = "field-group";
      const covLbl = document.createElement("label");
      covLbl.className = "field-label-sm";
      const covId = "ytUpCover_" + projId.replace(/[^a-zA-Z0-9_-]/g, "");
      covLbl.setAttribute("for", covId);
      covLbl.textContent = "Cover Thumbnail (optional)";
      const covSel = document.createElement("select");
      covSel.id = covId;
      covSel.className = "select-input yt-up-input";
      covSel.setAttribute("data-yt-up-cover", projId);
      const noneOpt = document.createElement("option");
      noneOpt.value = "";
      noneOpt.textContent = "No custom thumbnail";
      covSel.appendChild(noneOpt);
      covers.forEach((c) => {
        const opt = document.createElement("option");
        opt.value = c.id;
        opt.textContent = (c.pinned === true ? "(Pinned) " : "") + (c.title || c.id);
        covSel.appendChild(opt);
      });
      if (validCovInit) covSel.value = validCovInit;
      covGroup.appendChild(covLbl);
      covGroup.appendChild(covSel);
      formCol.appendChild(covGroup);

      // Smart Action Footer
      const actionBar = document.createElement("div");
      actionBar.className = "yt-up-actions";
      const dlLink = document.createElement("a");
      dlLink.className = "btn btn-ghost btn-sm yt-up-sec-btn";
      dlLink.textContent = "Download MP4";
      dlLink.setAttribute("data-yt-up-download", projId);

      const copyBtn = document.createElement("button");
      copyBtn.type = "button";
      copyBtn.className = "btn btn-ghost btn-sm yt-up-sec-btn";
      copyBtn.textContent = "Copy Title & Desc";
      copyBtn.setAttribute("data-yt-up-copy", projId);
      copyBtn.addEventListener("click", async () => {
        const payload = (String(titleInp.value || "").trim() + "\n\n" + String(descArea.value || "").trim()).trim();
        try {
          if (navigator.clipboard && navigator.clipboard.writeText) {
            await navigator.clipboard.writeText(payload);
            App.toast("Copied title & description! Paste right into YouTube.", "success");
          } else {
            throw new Error("no clipboard");
          }
        } catch (_err) {
          App.toast("Select and copy the title & description above to paste in YouTube.", "info");
        }
      });

      const refreshPreviewAndReady = () => {
        const vId = vidSel.value || "";
        const vItem = videos.find((x) => x.id === vId);
        const cId = covSel.value || "";
        const cItem = covers.find((x) => x.id === cId);
        const tVal = String(titleInp.value || "");
        const dVal = String(descArea.value || "");

        prevTitleEl.textContent = tVal.trim() || "Untitled YouTube Video";
        prevVidEl.textContent = vItem ? ("MP4: " + (vItem.title || vItem.id)) : "No Vault MP4 picked yet";

        thumbWrap.textContent = "";
        if (cItem) {
          const img = document.createElement("img");
          img.className = "yt-up-thumb-img";
          img.src = "/api/aux/vault/" + encodeURIComponent(cItem.id) + "/download?fmt=png&inline=1";
          img.alt = String(cItem.title || "Video cover");
          thumbWrap.appendChild(img);
        } else {
          const ph = document.createElement("span");
          ph.className = "yt-up-thumb-ph";
          ph.textContent = "16:9 Cover Preview";
          thumbWrap.appendChild(ph);
        }

        titleCount.textContent = tVal.length + " / 100";
        titleCount.classList.toggle("is-warn", tVal.length >= 90);
        descCount.textContent = dVal.length + " / 5000";
        descCount.classList.toggle("is-warn", dVal.length >= 4700);

        chipVid.classList.toggle("is-ready", Boolean(vItem));
        chipVid.textContent = vItem ? "Video Ready" : "No Video";
        chipTitle.classList.toggle("is-ready", Boolean(tVal.trim()));
        chipTitle.textContent = tVal.trim() ? "Title Ready" : "Need Title";
        chipCover.classList.toggle("is-ready", Boolean(cItem));
        chipCover.textContent = cItem ? "Cover Ready" : "Optional Cover";
        chipChaps.classList.toggle("is-ready", savedChapters.length > 0);
        chipChaps.textContent = savedChapters.length > 0 ? (savedChapters.length + " Chapters") : "No Chapters";

        if (vItem) {
          dlLink.href = "/api/aux/vault/" + encodeURIComponent(vItem.id) + "/download?fmt=mp4";
          dlLink.classList.remove("is-disabled");
          dlLink.removeAttribute("aria-disabled");
        } else {
          dlLink.removeAttribute("href");
          dlLink.classList.add("is-disabled");
          dlLink.setAttribute("aria-disabled", "true");
        }
      };

      vidSel.addEventListener("change", () => {
        st.uploadDraft[projId] = Object.assign({}, st.uploadDraft[projId], { video_vault_id: vidSel.value });
        refreshPreviewAndReady();
      });
      titleInp.addEventListener("input", () => {
        st.uploadDraft[projId] = Object.assign({}, st.uploadDraft[projId], { title: titleInp.value });
        refreshPreviewAndReady();
      });
      descArea.addEventListener("input", () => {
        st.uploadDraft[projId] = Object.assign({}, st.uploadDraft[projId], {
          description: descArea.value,
          descriptionEdited: true,
        });
        refreshPreviewAndReady();
      });
      covSel.addEventListener("change", () => {
        st.uploadDraft[projId] = Object.assign({}, st.uploadDraft[projId], { cover_vault_id: covSel.value });
        refreshPreviewAndReady();
      });

      refreshPreviewAndReady();

      if (st.connected) {
        const busy = Boolean(st.uploadBusy[projId]);
        const submitBtn = document.createElement("button");
        submitBtn.type = "button";
        submitBtn.className = "btn btn-make yt-up-primary-btn";
        submitBtn.setAttribute("data-yt-up-submit", projId);
        submitBtn.disabled = busy || !videos.length;
        submitBtn.textContent = busy ? "Uploading to YouTube..." : "Upload Video to YouTube";
        submitBtn.addEventListener("click", async () => {
          const vidId = vidSel.value || "";
          const titleVal = String(titleInp.value || "").trim();
          const descVal = String(descArea.value || "");
          const coverId = covSel.value || "";
          const privVal = (currentPriv === "public" && !st.allow_public) ? "private" : (currentPriv || "private");
          if (!vidId) {
            App.toast("Pick a video file from your Vault first!", "warn");
            return;
          }
          if (!titleVal) {
            App.toast("Give your YouTube video a title first!", "warn");
            return;
          }
          st.uploadBusy[projId] = true;
          st.uploadResult[projId] = null;
          mountYoutubeUploadDrawers(listEl);

          const body = {
            video_vault_id: vidId,
            project_id: projId,
            title: titleVal.slice(0, 100),
            description: descVal.slice(0, 5000),
            privacy_status: privVal,
          };
          if (coverId) body.cover_vault_id = coverId;

          const res = await App.api("/api/aux/youtube/upload", {
            method: "POST",
            body,
          });
          st.uploadBusy[projId] = false;

          if (res.ok && res.data && res.data.ok) {
            st.uploadResult[projId] = { ok: true, data: res.data };
            App.orbAction("success", "boom", "Uploaded to YouTube!");
            App.toast("Video uploaded to YouTube (" + String(res.data.privacy_status || privVal) + ")!", "success");
            await loadOauthStatus();
          } else {
            const errCode = (res.data && (res.data.message || res.data.error)) || "Upload did not finish. Try again!";
            st.uploadResult[projId] = { ok: false, error: String(errCode) };
            App.toast(String(errCode), "warn");
            mountYoutubeUploadDrawers(listEl);
          }
        });
        actionBar.appendChild(submitBtn);
        actionBar.appendChild(dlLink);
        actionBar.appendChild(copyBtn);
        drawer.appendChild(actionBar);
      } else {
        actionBar.appendChild(dlLink);
        actionBar.appendChild(copyBtn);
        drawer.appendChild(actionBar);

        const setupNote = document.createElement("div");
        setupNote.className = "yt-up-setup-note";
        const noteTxt = document.createElement("span");
        noteTxt.className = "helper-note";
        noteTxt.textContent = "Direct 1-tap upload needs a 1-time parent setup, or download & copy to post in the YouTube app!";
        const jumpSetupBtn = document.createElement("button");
        jumpSetupBtn.type = "button";
        jumpSetupBtn.className = "btn btn-ghost btn-sm";
        jumpSetupBtn.setAttribute("data-yt-up-parent-steps", projId);
        jumpSetupBtn.textContent = "Parent Setup Steps";
        jumpSetupBtn.addEventListener("click", () => {
          st.setupOpen = true;
          renderOauthCard();
          const card = document.getElementById("ytOauthCard");
          if (card && card.scrollIntoView) card.scrollIntoView({ behavior: "smooth", block: "center" });
        });
        setupNote.appendChild(noteTxt);
        setupNote.appendChild(jumpSetupBtn);
        drawer.appendChild(setupNote);
      }

      // 7. Result Box (Pure DOM textContent)
      const result = st.uploadResult[projId];
      if (result) {
        const resBox = document.createElement("div");
        resBox.className = "yt-upload-result" + (result.ok ? "" : " is-error");
        if (result.ok && result.data) {
          const line1 = document.createElement("strong");
          line1.textContent = "Uploaded! Privacy: " + String(result.data.privacy_status || "private");
          resBox.appendChild(line1);
          const safeWatch = validateSafeYoutubeWatchUrl(result.data.watch_url);
          if (safeWatch) {
            const link = document.createElement("a");
            link.className = "yt-upload-link";
            link.href = safeWatch;
            link.target = "_blank";
            link.rel = "noopener noreferrer";
            link.textContent = safeWatch;
            resBox.appendChild(link);
          }
          if (result.data.thumbnail_attached === false && result.data.thumbnail_note) {
            const tNote = document.createElement("span");
            tNote.className = "helper-note";
            tNote.textContent = String(result.data.thumbnail_note);
            resBox.appendChild(tNote);
          }
        } else {
          resBox.textContent = String(result.error || "Upload failed.");
        }
        drawer.appendChild(resBox);
      }

      mount.appendChild(drawer);
    });
  }

  /* ========================
     R19-B + R23-C: YOUTUBE 4-LAMP DROP KIT READINESS STRIP & GUIDED HELPER (pure DOM textContent)
     ======================== */
  function computeDropKitReadiness(proj) {
    const linked = Array.isArray(proj && proj.linked_items) ? proj.linked_items : [];
    const vaultMap = new Map(App.state.vaultItems.map((v) => [v.id, v]));

    let hasSong = false;
    let hasCover = false;
    linked.forEach((item) => {
      if (!item || !item.id) return;
      const full = vaultMap.get(item.id);
      if (!full) return;
      if (isYoutubeThumbnailItem(full)) {
        hasCover = true;
      } else if (isActiveAudioItem(full)) {
        hasSong = true;
      }
    });

    const extraPlan = (proj && ytState.lastPlans[proj.id]) || {};
    const rawChapters = (proj && ytState.chapterDrafts[proj.id])
      ? ytState.chapterDrafts[proj.id]
      : (Array.isArray(proj && proj.chapters) && proj.chapters.length
          ? proj.chapters
          : (Array.isArray(extraPlan.chapters) ? extraPlan.chapters : []));
    const chapCheck = validateChapters(normalizeChapterRows(rawChapters), getProjectDurationSecs(proj));
    const hasChapters = Boolean(chapCheck.canSave);

    const draftHook = proj && ytState.descDrafts[proj.id] ? ytState.descDrafts[proj.id].hook : "";
    const hasHook = Boolean(String((proj && proj.hook) || extraPlan.hook_15s || draftHook || "").trim());

    return {
      song: hasSong,
      cover: hasCover,
      chapters: hasChapters,
      hook: hasHook,
    };
  }

  function getNextDropKitStep(status) {
    if (!status) return "song";
    if (!status.song) return "song";
    if (!status.cover) return "cover";
    if (!status.chapters) return "chapters";
    if (!status.hook) return "hook";
    return null;
  }

  function handleReadinessLampClick(proj, lampKey) {
    if (!proj) return;
    if (lampKey === "cover") {
      prefillThumbnail({
        title: (proj.title || "Video") + " Cover",
        project_id: proj.id,
      });
      return;
    }

    // Expand this project's Details drawer (and subsection) BEFORE scrolling & focusing
    ytState.projectDetailsOpen[proj.id] = true;
    if (lampKey === "chapters") {
      ytState.chaptersOpen[proj.id] = true;
    } else if (lampKey === "hook") {
      ytState.descOpen[proj.id] = true;
    }

    if (lampKey === "song") {
      const hasAnyAudio = App.state.vaultItems.some(isActiveAudioItem);
      if (!hasAnyAudio && App.modules.studio && App.modules.studio.prefillComposer) {
        App.setTab("studio");
        const projSel = document.getElementById("studioProjectSelect");
        if (projSel && hasSelectOption(projSel, proj.id)) projSel.value = proj.id;
        App.modules.studio.prefillComposer({
          about: proj.topic || proj.title || "my YouTube video",
          title: (proj.title || "Video") + " Theme",
        });
        return;
      }
    }

    renderProjects(App.state.projects);
    if (lampKey === "song") {
      const picker = document.querySelector('[data-link-picker="' + CSS.escape(proj.id) + '"]');
      if (picker) {
        const firstAudio = App.state.vaultItems.find(isActiveAudioItem);
        if (firstAudio && hasSelectOption(picker, firstAudio.id)) {
          picker.value = firstAudio.id;
        }
        if (picker.scrollIntoView) picker.scrollIntoView({ behavior: "smooth", block: "center" });
        picker.focus();
        flashGuidedFocus(picker);
      }
    } else if (lampKey === "chapters") {
      const m = document.querySelector('[data-chapters-mount="' + CSS.escape(proj.id) + '"]');
      if (m) {
        if (m.scrollIntoView) m.scrollIntoView({ behavior: "smooth", block: "center" });
        const firstInput = m.querySelector("input, button");
        if (firstInput && firstInput.focus) firstInput.focus();
        flashGuidedFocus(m);
      }
    } else if (lampKey === "hook") {
      const inp = document.querySelector('[data-desc-hook="' + CSS.escape(proj.id) + '"]');
      if (inp) {
        if (inp.scrollIntoView) inp.scrollIntoView({ behavior: "smooth", block: "center" });
        inp.focus();
        flashGuidedFocus(inp);
      }
    }
  }

  function handleFinishThisVideo(proj) {
    if (!proj) return;
    const status = computeDropKitReadiness(proj);
    const nextStep = getNextDropKitStep(status);

    if (nextStep) {
      const stepHints = {
        song: "Next step: link or make a Song for this video!",
        cover: "Next step: paint a 16:9 Cover for this video!",
        chapters: "Next step: add Chapters starting at 0:00!",
        hook: "Next step: write a fun Hook for this video!",
      };
      App.toast(stepHints[nextStep] || "Let's finish the next step!", "info");
      handleReadinessLampClick(proj, nextStep);
      return;
    }

    // All 4 lamps ready: pre-select verified linked song + cover in visualizer selects (0 auto-render, 0 auto-export)
    const linked = Array.isArray(proj.linked_items) ? proj.linked_items : [];
    const activeAudio = linked
      .map((x) => App.state.vaultItems.find((v) => v.id === x.id))
      .find(isActiveAudioItem);
    const activeCover = linked
      .map((x) => App.state.vaultItems.find((v) => v.id === x.id))
      .find(isYoutubeThumbnailItem);

    syncVisualizerSelects();
    const songSel = document.getElementById("vizSongSelect");
    const coverSel = document.getElementById("vizCoverSelect");
    if (activeAudio && songSel && hasSelectOption(songSel, activeAudio.id)) {
      songSel.value = activeAudio.id;
    }
    if (activeCover && coverSel && hasSelectOption(coverSel, activeCover.id)) {
      coverSel.value = activeCover.id;
    }
    updateVizPreviewFrame();

    const dropBtn = document.querySelector('[data-drop-kit="' + CSS.escape(proj.id) + '"]');
    if (dropBtn) {
      if (dropBtn.scrollIntoView) dropBtn.scrollIntoView({ behavior: "smooth", block: "center" });
      dropBtn.focus();
      flashGuidedFocus(dropBtn);
    }
    App.toast("All 4 steps ready! Tap Download Drop Kit (.zip) when you are ready!", "success");
  }

  function renderReadinessStripInto(mount, proj) {
    if (!mount || !proj) return;
    mount.textContent = "";
    const status = computeDropKitReadiness(proj);
    const nextStep = getNextDropKitStep(status);
    const readyCount = [status.song, status.cover, status.chapters, status.hook].filter(Boolean).length;

    const wrap = document.createElement("div");
    wrap.className = "readiness-row";

    const strip = document.createElement("div");
    strip.className = "readiness-strip";
    strip.setAttribute("role", "group");
    strip.setAttribute("aria-label", "Drop Kit readiness");

    const lamps = [
      { key: "song", label: "Song", ready: status.song },
      { key: "cover", label: "Cover", ready: status.cover },
      { key: "chapters", label: "Chapters", ready: status.chapters },
      { key: "hook", label: "Hook / Desc", ready: status.hook },
    ];

    lamps.forEach((l) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "readiness-lamp " + (l.ready ? "is-ready" : "is-missing");
      btn.setAttribute("data-readiness-lamp", l.key);
      btn.setAttribute("data-readiness-proj", proj.id);
      btn.setAttribute("data-ready", l.ready ? "1" : "0");
      btn.title = l.ready ? (l.label + " ready! Tap to view.") : (l.label + " missing. Tap to add!");

      const dot = document.createElement("span");
      dot.className = "readiness-dot";
      dot.setAttribute("aria-hidden", "true");
      const txt = document.createElement("span");
      txt.textContent = l.label;

      btn.appendChild(dot);
      btn.appendChild(txt);
      btn.addEventListener("click", () => handleReadinessLampClick(proj, l.key));
      strip.appendChild(btn);
    });

    wrap.appendChild(strip);
    mount.appendChild(wrap);
  }

  function mountReadinessStrips(listEl) {
    if (!listEl) return;
    listEl.querySelectorAll("[data-readiness-mount]").forEach((mount) => {
      const pid = mount.getAttribute("data-readiness-mount") || "";
      const proj = App.state.projects.find((p) => p.id === pid);
      if (proj) renderReadinessStripInto(mount, proj);
    });
  }

  function refreshReadinessFor(projId) {
    const mount = Array.from(document.querySelectorAll("[data-readiness-mount]")).find(
      (el) => el.getAttribute("data-readiness-mount") === projId
    );
    const proj = App.state.projects.find((p) => p.id === projId);
    if (mount && proj) renderReadinessStripInto(mount, proj);
  }

  /* ========================
     R11-D: YOUTUBE CHAPTER TIMESTAMPS BUILDER (shared formatChaptersText)
     ======================== */
  function parseChapterTime(raw) {
    const s = String(raw == null ? "" : raw).trim();
    if (!s) return null;
    if (/^\d+$/.test(s)) {
      const n = Number(s);
      return Number.isSafeInteger(n) && n >= 0 ? n : null;
    }
    const parts = s.split(":");
    if (parts.length !== 2 && parts.length !== 3) return null;
    if (!parts.every((p) => /^\d{1,3}$/.test(p))) return null;
    const nums = parts.map((p) => Number(p));
    if (parts.length === 2) {
      const [m, sec] = nums;
      if (sec > 59) return null;
      return m * 60 + sec;
    }
    const [h, m, sec] = nums;
    if (m > 59 || sec > 59) return null;
    return h * 3600 + m * 60 + sec;
  }

  function formatChapterTime(secs) {
    const total = Math.max(0, Math.floor(Number(secs) || 0));
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const s = total % 60;
    const mm = String(m).padStart(2, "0");
    const ss = String(s).padStart(2, "0");
    return h > 0 ? (h + ":" + mm + ":" + ss) : (mm + ":" + ss);
  }

  function normalizeChapterRows(rawChapters) {
    if (!Array.isArray(rawChapters)) return [];
    const out = [];
    rawChapters.forEach((item) => {
      if (item && typeof item === "object") {
        const secs = typeof item.seconds === "number" ? item.seconds : parseChapterTime(item.time);
        const timeStr = typeof item.time === "string" && item.time.trim()
          ? item.time.trim()
          : (secs != null ? formatChapterTime(secs) : "00:00");
        out.push({ time: timeStr, title: String(item.title || "").trim() });
      } else if (typeof item === "string") {
        const m = item.trim().match(/^(\d{1,2}:\d{2}(?::\d{2})?)\s+(.+)$/);
        if (m) {
          out.push({ time: m[1], title: m[2].trim() });
        } else if (item.trim()) {
          out.push({ time: "", title: item.trim() });
        }
      }
    });
    return out;
  }

  function formatChaptersText(chapters) {
    const rows = normalizeChapterRows(chapters);
    return rows
      .map((row) => {
        const secs = parseChapterTime(row.time);
        const title = String(row.title || "").trim();
        if (secs === null || !title) return "";
        return formatChapterTime(secs) + " " + title;
      })
      .filter(Boolean)
      .join("\n");
  }

  function getProjectDurationSecs(proj) {
    if (!proj) return null;
    const linked = Array.isArray(proj.linked_items) ? proj.linked_items : [];
    const vaultMap = new Map(App.state.vaultItems.map((v) => [v.id, v]));
    // Prefer linked MP4 video duration, then any linked audio track duration
    let fallbackAudio = null;
    for (let i = 0; i < linked.length; i += 1) {
      const full = vaultMap.get(linked[i].id) || linked[i];
      const dur = Number(full.duration_secs || full.duration || 0);
      if (!(dur > 0)) continue;
      const cat = String(full.category || full.kind || "").toLowerCase();
      if (cat === "video" || cat === "visualizer") return dur;
      if (cat !== "thumbnail" && cat !== "pack_icon" && fallbackAudio === null) {
        fallbackAudio = dur;
      }
    }
    return fallbackAudio;
  }

  function validateChapters(rows, durationSecs) {
    const parsed = [];
    let allRowsValid = true;
    (Array.isArray(rows) ? rows : []).forEach((row) => {
      const timeRaw = String((row && row.time) || "").trim();
      const title = String((row && row.title) || "").trim();
      if (!timeRaw && !title) return;
      const secs = parseChapterTime(timeRaw);
      if (secs === null || !title) {
        allRowsValid = false;
      } else {
        parsed.push({ seconds: secs, time: formatChapterTime(secs), title });
      }
    });

    const startsZero = parsed.length > 0 && parsed[0].seconds === 0;
    const minThree = parsed.length >= 3;
    let gapsTenSecs = parsed.length >= 2;
    if (parsed.length < 2) {
      gapsTenSecs = false;
    } else {
      for (let i = 1; i < parsed.length; i += 1) {
        if (parsed[i].seconds - parsed[i - 1].seconds < 10) {
          gapsTenSecs = false;
          break;
        }
      }
    }

    let endGapStatus = "unverified";
    let endGapPass = true;
    const knownDur = Number(durationSecs);
    if (knownDur > 0 && parsed.length > 0) {
      const lastStart = parsed[parsed.length - 1].seconds;
      if (lastStart + 10 <= knownDur) {
        endGapStatus = "verified";
        endGapPass = true;
      } else {
        endGapStatus = "failed";
        endGapPass = false;
      }
    }

    const canSave = allRowsValid && startsZero && minThree && gapsTenSecs && endGapPass;
    return {
      parsed,
      allRowsValid,
      startsZero,
      minThree,
      gapsTenSecs,
      endGapStatus,
      endGapPass,
      durationSecs: knownDur > 0 ? knownDur : null,
      canSave,
    };
  }

  function getChapterDraft(proj) {
    if (!ytState.chapterDrafts[proj.id]) {
      const extraPlan = ytState.lastPlans[proj.id] || {};
      const src = Array.isArray(proj.chapters) && proj.chapters.length
        ? proj.chapters
        : (Array.isArray(extraPlan.chapters) ? extraPlan.chapters : []);
      const parsed = normalizeChapterRows(src);
      ytState.chapterDrafts[proj.id] = parsed.length
        ? parsed
        : [
            { time: "00:00", title: "Intro" },
            { time: "00:15", title: "Main Challenge" },
            { time: "00:35", title: "Final Moment" },
          ];
    }
    return ytState.chapterDrafts[proj.id];
  }

  function renderChaptersBuilderInto(mount, proj) {
    if (!mount || !proj) return;
    mount.textContent = "";

    const savedCount = Array.isArray(proj.chapters) ? proj.chapters.length : 0;
    const isOpen = Boolean(ytState.chaptersOpen[proj.id]);

    const wrap = document.createElement("div");
    wrap.className = "chapters-builder";

    const head = document.createElement("div");
    head.className = "card-head-row";
    const headLeft = document.createElement("div");
    const lbl = document.createElement("span");
    lbl.className = "plan-label";
    lbl.textContent = "YouTube Chapters Builder";
    headLeft.appendChild(lbl);

    const toggleBtn = document.createElement("button");
    toggleBtn.type = "button";
    toggleBtn.className = "btn btn-ghost btn-sm";
    toggleBtn.setAttribute("data-chapters-toggle", proj.id);
    toggleBtn.setAttribute("aria-expanded", isOpen ? "true" : "false");
    toggleBtn.textContent = isOpen
      ? "Hide Chapters Builder"
      : (savedCount ? ("Edit Chapters (" + savedCount + ")") : "Build Chapters");
    toggleBtn.addEventListener("click", () => {
      ytState.chaptersOpen[proj.id] = !ytState.chaptersOpen[proj.id];
      renderChaptersBuilderInto(mount, proj);
    });

    head.appendChild(headLeft);
    head.appendChild(toggleBtn);
    wrap.appendChild(head);

    if (!isOpen) {
      mount.appendChild(wrap);
      return;
    }

    const rows = getChapterDraft(proj);
    const durSecs = getProjectDurationSecs(proj);

    const rowsWrap = document.createElement("div");
    rowsWrap.className = "chapter-rows";

    const rulesList = document.createElement("ul");
    rulesList.className = "chapter-rules-list";

    const previewBox = document.createElement("pre");
    previewBox.className = "chapter-preview-code";

    const saveBtn = document.createElement("button");
    saveBtn.type = "button";
    saveBtn.className = "btn btn-teal btn-sm";
    saveBtn.setAttribute("data-chapters-save", proj.id);
    saveBtn.textContent = "Save Chapters";

    function syncValidationUi() {
      const check = validateChapters(rows, durSecs);
      rulesList.textContent = "";

      const ruleDefs = [
        {
          status: check.startsZero ? "pass" : "fail",
          text: "First chapter starts at 00:00",
        },
        {
          status: check.minThree ? "pass" : "fail",
          text: "At least 3 titled chapters (" + check.parsed.length + "/3)",
        },
        {
          status: check.gapsTenSecs ? "pass" : "fail",
          text: "Every chapter is at least 10s apart in order",
        },
        {
          status: check.endGapStatus === "verified" ? "pass" : (check.endGapStatus === "failed" ? "fail" : "unverified"),
          text: check.durationSecs
            ? ("Final chapter >= 10s before end (" + formatChapterTime(Math.round(check.durationSecs)) + ")")
            : "Final chapter >= 10s before end (unverified: link a track or MP4 to check duration)",
        },
      ];

      ruleDefs.forEach((r) => {
        const li = document.createElement("li");
        li.className = "chapter-rule-item";
        const pill = document.createElement("span");
        pill.className = "status-pill " + (
          r.status === "pass" ? "status-teal" : (r.status === "unverified" ? "status-amber" : "status-blush")
        );
        pill.textContent = r.status === "pass" ? "PASS" : (r.status === "unverified" ? "UNVERIFIED" : "FIX");
        const span = document.createElement("span");
        span.textContent = r.text;
        li.appendChild(pill);
        li.appendChild(span);
        rulesList.appendChild(li);
      });

      const formatted = formatChaptersText(rows);
      previewBox.textContent = formatted || "00:00 Intro";
      saveBtn.disabled = !check.canSave;
      copyYtBtn.disabled = !check.canSave;
      copyYtBtn.title = check.canSave
        ? "Copy paste-ready YouTube description with chapters and hashtags!"
        : "Pass all 4 YouTube chapter rules first (00:00 start, >=3 chapters, ascending, >=10s apart).";
      refreshDescriptionPreviewFor(proj.id);
      refreshReadinessFor(proj.id);
    }

    function rebuildRows() {
      rowsWrap.textContent = "";
      rows.forEach((row, idx) => {
        const rDiv = document.createElement("div");
        rDiv.className = "chapter-edit-row";

        const timeInp = document.createElement("input");
        timeInp.type = "text";
        timeInp.className = "text-input chapter-time-input";
        timeInp.value = row.time;
        timeInp.placeholder = "00:00";
        timeInp.maxLength = 8;
        timeInp.setAttribute("aria-label", "Chapter " + (idx + 1) + " timestamp");
        timeInp.addEventListener("input", () => {
          row.time = timeInp.value;
          syncValidationUi();
        });

        const titleInp = document.createElement("input");
        titleInp.type = "text";
        titleInp.className = "text-input chapter-title-input";
        titleInp.value = row.title;
        titleInp.placeholder = "Chapter title...";
        titleInp.maxLength = 80;
        titleInp.setAttribute("aria-label", "Chapter " + (idx + 1) + " title");
        titleInp.addEventListener("input", () => {
          row.title = titleInp.value;
          syncValidationUi();
        });

        const remBtn = document.createElement("button");
        remBtn.type = "button";
        remBtn.className = "btn btn-ghost btn-sm";
        remBtn.textContent = "Remove";
        remBtn.setAttribute("aria-label", "Remove chapter " + (idx + 1));
        remBtn.addEventListener("click", () => {
          rows.splice(idx, 1);
          rebuildRows();
        });

        rDiv.appendChild(timeInp);
        rDiv.appendChild(titleInp);
        rDiv.appendChild(remBtn);
        rowsWrap.appendChild(rDiv);
      });
      syncValidationUi();
    }

    const actions = document.createElement("div");
    actions.className = "vault-actions-row";

    const addBtn = document.createElement("button");
    addBtn.type = "button";
    addBtn.className = "btn btn-ghost btn-sm";
    addBtn.setAttribute("data-chapters-add", proj.id);
    addBtn.textContent = "+ Add Chapter";
    addBtn.addEventListener("click", () => {
      let nextSecs = 0;
      if (rows.length > 0) {
        const lastSecs = parseChapterTime(rows[rows.length - 1].time);
        nextSecs = lastSecs !== null ? (lastSecs + 15) : (rows.length * 15);
      }
      rows.push({ time: formatChapterTime(nextSecs), title: "" });
      rebuildRows();
    });

    const copyBtn = document.createElement("button");
    copyBtn.type = "button";
    copyBtn.className = "btn btn-primary btn-sm";
    copyBtn.setAttribute("data-chapters-copy", proj.id);
    copyBtn.textContent = "Copy Chapters";
    copyBtn.addEventListener("click", () => {
      const text = formatChaptersText(rows);
      if (!text) {
        App.toast("Add chapter times and titles first!", "warn");
        return;
      }
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(() => {
          App.toast("Copied YouTube chapters!", "success");
        }).catch(() => {
          App.toast("Chapters ready in the preview box!", "info");
        });
      } else {
        App.toast("Chapters ready in the preview box!", "info");
      }
    });

    // R27-C: 1-Tap "Copy for YouTube" gated strictly on 4-rule chapter pass (reuses buildYoutubeDescription)
    const copyYtBtn = document.createElement("button");
    copyYtBtn.type = "button";
    copyYtBtn.className = "btn btn-teal btn-sm copy-youtube-btn";
    copyYtBtn.setAttribute("data-chapters-copy-yt", proj.id);
    copyYtBtn.textContent = "Copy for YouTube";
    copyYtBtn.disabled = true;
    copyYtBtn.addEventListener("click", () => {
      const check = validateChapters(rows, durSecs);
      if (!check.canSave) {
        App.toast("Fix the 4-rule YouTube chapter checklist first!", "warn");
        return;
      }
      const built = buildPasteReadyYoutubeText(proj, getDescDraft(proj), rows);
      if (!built || !built.chaptersIncluded || !built.text) {
        App.toast("Fix the 4-rule YouTube chapter checklist first!", "warn");
        return;
      }
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(built.text).then(() => {
          App.toast("Copied paste-ready YouTube description + chapters!", "success");
        }).catch(() => {
          App.toast("Could not copy automatically. Open Build Description to copy!", "info");
        });
      } else {
        App.toast("Could not copy automatically. Open Build Description to copy!", "info");
      }
    });

    saveBtn.addEventListener("click", async () => {
      const check = validateChapters(rows, durSecs);
      if (!check.canSave) {
        App.toast("Fix the YouTube chapter checklist items first!", "warn");
        return;
      }
      saveBtn.disabled = true;
      saveBtn.textContent = "Saving...";
      const body = { chapters: check.parsed };
      if (check.durationSecs) body.duration_secs = check.durationSecs;
      const res = await App.api("/api/aux/youtube/projects/" + encodeURIComponent(proj.id) + "/chapters", {
        method: "POST",
        body,
      });
      saveBtn.disabled = false;
      saveBtn.textContent = "Save Chapters";
      if (res.ok && res.data) {
        if (Array.isArray(res.data.structured)) {
          ytState.chapterDrafts[proj.id] = res.data.structured.map((c) => ({
            time: c.time || formatChapterTime(c.seconds),
            title: c.title || "",
          }));
        }
        App.orbAction("success", "spark", "Chapters saved!");
        App.toast("Chapters saved and added to your Drop Kit README!", "success");
        await loadProjects();
      } else {
        App.toast((res.data && (res.data.message || res.data.error)) || "Could not save chapters right now.", "error");
      }
    });

    actions.appendChild(addBtn);
    actions.appendChild(copyBtn);
    actions.appendChild(copyYtBtn);
    actions.appendChild(saveBtn);

    wrap.appendChild(rowsWrap);
    wrap.appendChild(rulesList);
    wrap.appendChild(previewBox);
    wrap.appendChild(actions);
    mount.appendChild(wrap);

    rebuildRows();
  }

  function mountChaptersBuilders(listEl) {
    if (!listEl) return;
    listEl.querySelectorAll("[data-chapters-mount]").forEach((mount) => {
      const pid = mount.getAttribute("data-chapters-mount") || "";
      const proj = App.state.projects.find((p) => p.id === pid);
      if (proj) renderChaptersBuilderInto(mount, proj);
    });
  }

  /* ========================
     R13-D: YOUTUBE DESCRIPTION & HASHTAGS BUILDER (Copy Description, <=5000 chars)
     ======================== */
  const YT_DESC_MAX_CHARS = 5000;
  const YT_MAX_HASHTAGS = 8;

  function scrubDescLine(raw) {
    return String(raw == null ? "" : raw)
      .replace(/[\u0000-\u001f\u007f]+/g, " ")
      .replace(/[\u2014\u2013]/g, "-")
      .replace(/\b(?:\d{1,3}\.){3}\d{1,3}(?::\d{1,5})?\b/g, "")
      .replace(/\s+/g, " ")
      .trim();
  }

  function scrubDescMultiline(raw) {
    return String(raw == null ? "" : raw)
      .replace(/\r\n?/g, "\n")
      .replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]+/g, " ")
      .replace(/[\u2014\u2013]/g, "-")
      .replace(/\b(?:\d{1,3}\.){3}\d{1,3}(?::\d{1,5})?\b/g, "")
      .split("\n")
      .map((line) => line.replace(/\s+$/g, ""))
      .join("\n")
      .replace(/\n{3,}/g, "\n\n")
      .trim();
  }

  function parseValidatedHashtags(raw) {
    const tokens = String(raw == null ? "" : raw)
      .replace(/[\r\n,;]+/g, " ")
      .split(/\s+/)
      .filter(Boolean);
    const seen = new Set();
    const valid = [];
    let invalidCount = 0;
    let extraCount = 0;

    tokens.forEach((tok) => {
      const cleaned = tok.replace(/^#+/, "").replace(/[^A-Za-z0-9_]/g, "");
      if (!cleaned) {
        invalidCount += 1;
        return;
      }
      const key = cleaned.toLowerCase();
      if (seen.has(key)) return;
      seen.add(key);
      if (valid.length < YT_MAX_HASHTAGS) {
        valid.push("#" + cleaned.slice(0, 32));
      } else {
        extraCount += 1;
      }
    });

    return {
      tags: valid,
      invalidCount,
      extraCount,
      overLimit: extraCount > 0,
    };
  }

  function getLinkedMusicCredits(proj) {
    const linked = Array.isArray(proj && proj.linked_items) ? proj.linked_items : [];
    const vaultMap = new Map(App.state.vaultItems.map((v) => [v.id, v]));
    const credits = [];
    const seen = new Set();
    linked.forEach((item) => {
      const full = vaultMap.get(item.id) || item;
      const cat = String(full.category || full.kind || "").toLowerCase();
      if (cat === "thumbnail" || cat === "pack_icon" || cat === "overlay_thumb") return;
      const title = scrubDescLine(full.title || item.title || "");
      if (!title) return;
      const key = title.toLowerCase();
      if (seen.has(key)) return;
      seen.add(key);
      credits.push(title);
    });
    return credits;
  }

  function buildYoutubeDescription(proj, opts) {
    const options = opts || {};
    const title = scrubDescLine((proj && proj.title) || "Untitled Video");
    const hookText = scrubDescMultiline(options.hook || "");
    const credits = getLinkedMusicCredits(proj);

    // Check chapters: use current draft if open/edited, else saved project chapters
    const extraPlan = (proj && ytState.lastPlans[proj.id]) || {};
    const rawChapters = Array.isArray(options.chapters)
      ? options.chapters
      : (proj && ytState.chapterDrafts[proj.id])
        ? ytState.chapterDrafts[proj.id]
        : (Array.isArray(proj && proj.chapters) && proj.chapters.length
            ? proj.chapters
            : (Array.isArray(extraPlan.chapters) ? extraPlan.chapters : []));

    const durSecs = getProjectDurationSecs(proj);
    const chapCheck = validateChapters(normalizeChapterRows(rawChapters), durSecs);
    const chaptersText = chapCheck.canSave ? formatChaptersText(chapCheck.parsed) : "";
    const chaptersIncluded = Boolean(chapCheck.canSave && chaptersText);

    const parsedTags = parseValidatedHashtags(options.hashtags || "");
    const blocks = [];
    if (title) blocks.push(title);
    if (hookText) blocks.push(hookText);
    if (credits.length) {
      blocks.push("Music made in AUX Song Lab:\n" + credits.map((c) => "- " + c).join("\n"));
    }
    if (chaptersIncluded) {
      blocks.push("Chapters:\n" + chaptersText);
    }
    if (parsedTags.tags.length) {
      blocks.push(parsedTags.tags.join(" "));
    }

    const text = blocks
      .join("\n\n")
      .replace(/[\u2014\u2013]/g, "-")
      .replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]+/g, "")
      .replace(/\b(?:\d{1,3}\.){3}\d{1,3}(?::\d{1,5})?\b/g, "");
    return {
      text,
      charCount: text.length,
      overLimit: text.length > YT_DESC_MAX_CHARS,
      chaptersIncluded,
      chapterCount: chaptersIncluded ? chapCheck.parsed.length : 0,
      creditsCount: credits.length,
      tags: parsedTags.tags,
      extraTagCount: parsedTags.extraCount,
      invalidTagCount: parsedTags.invalidCount,
    };
  }

  function buildPasteReadyYoutubeText(proj, draft, chapters) {
    const d = draft || getDescDraft(proj);
    const built = buildYoutubeDescription(proj, {
      hook: d && d.hook ? d.hook : "",
      hashtags: d && d.hashtags ? d.hashtags : "",
      chapters,
    });
    const safeText = built.text.length > YT_DESC_MAX_CHARS
      ? built.text.slice(0, YT_DESC_MAX_CHARS).trimEnd()
      : built.text;
    return Object.assign({}, built, {
      text: safeText,
      charCount: safeText.length,
      overLimit: false,
    });
  }

  function getDescDraft(proj) {
    if (!ytState.descDrafts[proj.id]) {
      const extraPlan = ytState.lastPlans[proj.id] || {};
      ytState.descDrafts[proj.id] = {
        hook: String(proj.hook || extraPlan.hook_15s || proj.topic || "").trim(),
        hashtags: "#Minecraft #MyCraft #GamingMusic",
      };
    }
    return ytState.descDrafts[proj.id];
  }

  function refreshDescriptionPreviewFor(projId) {
    const mount = Array.from(document.querySelectorAll("[data-desc-mount]")).find(
      (el) => el.getAttribute("data-desc-mount") === projId
    );
    if (!mount || !ytState.descOpen[projId]) return;
    const proj = App.state.projects.find((p) => p.id === projId);
    if (proj && typeof mount._syncDesc === "function") {
      mount._syncDesc();
    }
  }

  function renderDescriptionBuilderInto(mount, proj) {
    if (!mount || !proj) return;
    mount.textContent = "";

    const isOpen = Boolean(ytState.descOpen[proj.id]);
    const wrap = document.createElement("div");
    wrap.className = "desc-builder";

    const head = document.createElement("div");
    head.className = "card-head-row";
    const headLeft = document.createElement("div");
    const lbl = document.createElement("span");
    lbl.className = "plan-label";
    lbl.textContent = "YouTube Description & Hashtags Builder";
    headLeft.appendChild(lbl);

    const toggleBtn = document.createElement("button");
    toggleBtn.type = "button";
    toggleBtn.className = "btn btn-ghost btn-sm";
    toggleBtn.setAttribute("data-desc-toggle", proj.id);
    toggleBtn.setAttribute("aria-expanded", isOpen ? "true" : "false");
    toggleBtn.textContent = isOpen ? "Hide Description Builder" : "Build Description";
    toggleBtn.addEventListener("click", () => {
      ytState.descOpen[proj.id] = !ytState.descOpen[proj.id];
      renderDescriptionBuilderInto(mount, proj);
    });

    head.appendChild(headLeft);
    head.appendChild(toggleBtn);
    wrap.appendChild(head);

    if (!isOpen) {
      mount.appendChild(wrap);
      return;
    }

    const draft = getDescDraft(proj);

    const hookGroup = document.createElement("div");
    hookGroup.className = "field-group";
    const hookLbl = document.createElement("label");
    hookLbl.className = "field-label-sm";
    hookLbl.textContent = "Hook / Intro Blurb";
    const hookId = "descHook_" + String(proj.id || "").replace(/[^a-zA-Z0-9_-]/g, "");
    hookLbl.setAttribute("for", hookId);
    const hookInput = document.createElement("textarea");
    hookInput.id = hookId;
    hookInput.className = "text-area";
    hookInput.rows = 2;
    hookInput.maxLength = 2400;
    hookInput.placeholder = "Tell viewers what happens in this video!";
    hookInput.value = draft.hook;
    hookInput.setAttribute("data-desc-hook", proj.id);
    hookGroup.appendChild(hookLbl);
    hookGroup.appendChild(hookInput);

    const tagsGroup = document.createElement("div");
    tagsGroup.className = "field-group";
    const tagsLbl = document.createElement("label");
    tagsLbl.className = "field-label-sm";
    tagsLbl.textContent = "Hashtags (up to 8; YouTube shows first 3 above your title!)";
    const tagsId = "descTags_" + String(proj.id || "").replace(/[^a-zA-Z0-9_-]/g, "");
    tagsLbl.setAttribute("for", tagsId);
    const tagsInput = document.createElement("input");
    tagsInput.id = tagsId;
    tagsInput.type = "text";
    tagsInput.className = "text-input";
    tagsInput.maxLength = 240;
    tagsInput.placeholder = "#Minecraft #MyCraft #GamingMusic";
    tagsInput.value = draft.hashtags;
    tagsInput.setAttribute("data-desc-tags", proj.id);
    tagsGroup.appendChild(tagsLbl);
    tagsGroup.appendChild(tagsInput);

    const tagsChipRow = document.createElement("div");
    tagsChipRow.className = "desc-tags-row";

    const statusRow = document.createElement("div");
    statusRow.className = "desc-status-row";

    const counterPill = document.createElement("span");
    counterPill.className = "status-pill status-teal";
    counterPill.setAttribute("data-desc-counter", proj.id);

    const chapPill = document.createElement("span");
    chapPill.className = "status-pill status-purple";
    chapPill.setAttribute("data-desc-chap-status", proj.id);

    statusRow.appendChild(counterPill);
    statusRow.appendChild(chapPill);

    const previewBox = document.createElement("pre");
    previewBox.className = "desc-preview-code";
    previewBox.setAttribute("data-desc-preview", proj.id);

    const actions = document.createElement("div");
    actions.className = "vault-actions-row";
    const copyBtn = document.createElement("button");
    copyBtn.type = "button";
    copyBtn.className = "btn btn-teal btn-sm";
    copyBtn.setAttribute("data-desc-copy", proj.id);
    copyBtn.textContent = "Copy Description";
    actions.appendChild(copyBtn);

    function syncDescUi() {
      const built = buildYoutubeDescription(proj, draft);
      counterPill.textContent = built.charCount + " / " + YT_DESC_MAX_CHARS + " chars";
      counterPill.className = "status-pill " + (
        built.overLimit ? "status-blush" : (built.charCount > 4500 ? "status-amber" : "status-teal")
      );

      if (built.chaptersIncluded) {
        chapPill.className = "status-pill status-teal";
        chapPill.textContent = "Chapters included (" + built.chapterCount + ")";
      } else {
        chapPill.className = "status-pill status-amber";
        chapPill.textContent = "Chapters skipped (needs >=3 valid 00:00 chapters)";
      }

      tagsChipRow.textContent = "";
      built.tags.forEach((tag) => {
        const chip = document.createElement("span");
        chip.className = "status-pill status-purple";
        chip.textContent = tag;
        tagsChipRow.appendChild(chip);
      });
      if (built.extraTagCount > 0) {
        const warnChip = document.createElement("span");
        warnChip.className = "status-pill status-amber";
        warnChip.textContent = "Max 8 tags (extra " + built.extraTagCount + " trimmed)";
        tagsChipRow.appendChild(warnChip);
      }

      previewBox.textContent = built.text;
      copyBtn.disabled = built.overLimit || !built.text;
    }

    mount._syncDesc = syncDescUi;

    hookInput.addEventListener("input", () => {
      draft.hook = hookInput.value;
      syncDescUi();
      refreshReadinessFor(proj.id);
    });
    tagsInput.addEventListener("input", () => {
      draft.hashtags = tagsInput.value;
      syncDescUi();
    });
    copyBtn.addEventListener("click", () => {
      const built = buildYoutubeDescription(proj, draft);
      if (built.overLimit || !built.text) {
        App.toast("Keep your YouTube description under 5000 characters first!", "warn");
        return;
      }
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(built.text).then(() => {
          App.toast("Copied YouTube description!", "success");
        }).catch(() => {
          App.toast("Description ready in the preview box!", "info");
        });
      } else {
        App.toast("Description ready in the preview box!", "info");
      }
    });

    wrap.appendChild(hookGroup);
    wrap.appendChild(tagsGroup);
    wrap.appendChild(tagsChipRow);
    wrap.appendChild(statusRow);
    wrap.appendChild(previewBox);
    wrap.appendChild(actions);
    mount.appendChild(wrap);

    syncDescUi();
  }

  function mountDescriptionBuilders(listEl) {
    if (!listEl) return;
    listEl.querySelectorAll("[data-desc-mount]").forEach((mount) => {
      const pid = mount.getAttribute("data-desc-mount") || "";
      const proj = App.state.projects.find((p) => p.id === pid);
      if (proj) renderDescriptionBuilderInto(mount, proj);
    });
  }

  /* ========================
     R6-C: ONE-TAP YOUTUBE DROP KIT (async MP4 render + verified zip)
     ======================== */
  function findDropKitStage(projId) {
    return Array.from(document.querySelectorAll("[data-drop-kit-stage]")).find(
      (el) => el.getAttribute("data-drop-kit-stage") === projId
    ) || null;
  }

  function renderDropKitStage(projId) {
    const stage = findDropKitStage(projId);
    const info = ytState.dropKits[projId];
    if (!stage) return;
    if (!info) {
      stage.classList.add("hidden");
      stage.textContent = "";
      return;
    }
    stage.classList.remove("hidden");
    stage.textContent = "";

    const top = document.createElement("div");
    top.className = "job-stage-top";
    const label = document.createElement("span");
    label.className = "job-stage-label";
    label.textContent = info.label || "Building your Drop Kit...";
    const pill = document.createElement("span");
    pill.className = "status-pill " + (info.failed ? "status-blush" : "status-teal");
    pill.textContent = info.failed ? "Needs a retry" : (Math.round(info.pct || 0) + "%");
    top.appendChild(label);
    top.appendChild(pill);
    stage.appendChild(top);

    if (!info.failed) {
      const prog = document.createElement("progress");
      prog.className = "progress-meter";
      prog.max = 100;
      prog.value = Math.max(5, Math.min(100, Number(info.pct || 0)));
      stage.appendChild(prog);
    }

    const contents = document.createElement("div");
    contents.className = "drop-kit-contents";
    ["MP4", "Masters", "Thumb", "Bedrock Pack", "README"].forEach((name) => {
      const chip = document.createElement("span");
      chip.className = "status-pill status-purple";
      chip.textContent = name;
      contents.appendChild(chip);
    });
    stage.appendChild(contents);
  }

  function setDropKitState(projId, patch) {
    if (patch === null) {
      delete ytState.dropKits[projId];
    } else {
      ytState.dropKits[projId] = Object.assign({}, ytState.dropKits[projId] || {}, patch);
    }
    renderDropKitStage(projId);
  }

  function setDropKitButtonsBusy(projId, busy) {
    document.querySelectorAll("[data-drop-kit]").forEach((btn) => {
      if (btn.getAttribute("data-drop-kit") === projId) {
        btn.disabled = Boolean(busy);
        btn.textContent = busy ? "Building Drop Kit..." : "Download YouTube Drop Kit (.zip)";
      }
    });
  }

  function finishDropKitDownload(proj, data) {
    const fallback = "/api/aux/youtube/projects/" + encodeURIComponent(proj.id) + "/drop-kit.zip";
    const url = App.safeUrl((data && (data.download_url || data.url)) || fallback) || fallback;
    const safeName = String(proj.title || "youtube-drop-kit").replace(/[^a-zA-Z0-9_-]+/g, "-").slice(0, 48) || "youtube-drop-kit";
    setDropKitState(proj.id, { pct: 100, label: "Drop Kit verified! Downloading now...", failed: false });
    App.triggerDownload(url, safeName + "-drop-kit.zip");
    App.orbAction("success", "boom", "Drop Kit ready!");
    App.toast("Your YouTube Drop Kit is downloading: MP4 + Masters + Thumb + Bedrock Pack + README!", "success");
    window.setTimeout(() => setDropKitState(proj.id, null), 6000);
  }

  async function pollDropKitJob(proj, jobId, attempt) {
    const res = await App.api("/api/aux/studio/jobs/" + encodeURIComponent(jobId));
    const job = res.ok && res.data ? res.data.job : null;
    if (!job) {
      if (attempt > 240) {
        setDropKitState(proj.id, { failed: true, label: "The video render took too long. Tap the Drop Kit button to try again!" });
        setDropKitButtonsBusy(proj.id, false);
        return;
      }
      window.setTimeout(() => pollDropKitJob(proj, jobId, attempt + 1), 2500);
      return;
    }

    const st = String(job.status || "QUEUED");
    if (st === "FAILED") {
      setDropKitState(proj.id, { failed: true, label: job.error || "The music video render hit a bump. Tap the Drop Kit button to try again!" });
      setDropKitButtonsBusy(proj.id, false);
      return;
    }
    if (st === "READY") {
      setDropKitState(proj.id, { pct: 85, label: "Video ready! Packing and checking every file..." });
      requestDropKit(proj, attempt + 1);
      return;
    }

    const pct = Math.max(10, Math.min(80, Number(job.progress_pct || 30) * 0.8));
    setDropKitState(proj.id, { pct, label: job.stage_label || "Rendering your 16:9 music video first..." });
    window.setTimeout(() => pollDropKitJob(proj, jobId, attempt + 1), 2000);
  }

  async function requestDropKit(proj, attempt) {
    const tries = Number(attempt || 0);
    if (tries > 260) {
      setDropKitState(proj.id, { failed: true, label: "Drop Kit took too long. Tap the button to try again!" });
      setDropKitButtonsBusy(proj.id, false);
      return;
    }

    const res = await App.api("/api/aux/youtube/projects/" + encodeURIComponent(proj.id) + "/drop-kit", {
      method: "POST",
      body: {},
    });

    if (res.status === 202 && res.data && res.data.job && res.data.job.id) {
      setDropKitState(proj.id, { pct: 12, label: res.data.job.stage_label || "Rendering the missing 16:9 music video first..." });
      pollDropKitJob(proj, res.data.job.id, tries + 1);
      return;
    }

    if (res.ok) {
      setDropKitButtonsBusy(proj.id, false);
      finishDropKitDownload(proj, res.data);
      return;
    }

    setDropKitButtonsBusy(proj.id, false);
    const msg = (res.data && (res.data.message || res.data.error)) || "Link a song to this video first, then try the Drop Kit again!";
    setDropKitState(proj.id, { failed: true, label: msg });
    App.toast(msg, "warn");
  }

  function startDropKit(projId) {
    const proj = App.state.projects.find((p) => p.id === projId);
    if (!proj) return;
    if (ytState.dropKits[projId] && !ytState.dropKits[projId].failed && ytState.dropKits[projId].pct < 100) {
      App.toast("Your Drop Kit is already being built!", "info");
      return;
    }
    setDropKitButtonsBusy(projId, true);
    setDropKitState(projId, { pct: 6, label: "Checking your song, thumbnail, and video...", failed: false });
    App.orbAction("acting", "whirl", "Building Drop Kit...");
    requestDropKit(proj, 0);
  }

  async function runPlanForProject(proj, btnEl) {
    if (!proj) return;
    if (btnEl) {
      btnEl.disabled = true;
      btnEl.textContent = "Planning...";
    }
    App.orbAction("thinking", "spark", "Planning video...");

    const excluded = Array.from(ytState.excludedFactIds);
    const body = {
      topic: proj.topic || proj.title,
      title: proj.title,
      project_id: proj.id,
    };
    if (excluded.length) {
      body.excluded_fact_ids = excluded;
    }

    const res = await App.api("/api/aux/youtube/plan", {
      method: "POST",
      body,
    });

    if (btnEl) {
      btnEl.disabled = false;
      btnEl.textContent = "Help Me Plan This Video";
    }

    if (res.ok && res.data && res.data.plan) {
      ytState.lastPlans[proj.id] = res.data.plan;
      ytState.projectDetailsOpen[proj.id] = true;
      const cited = Array.isArray(res.data.cited_facts)
        ? res.data.cited_facts
        : (Array.isArray(res.data.plan.cited_facts) ? res.data.plan.cited_facts : []);
      ytState.lastCitedFacts[proj.id] = cited;
      App.orbAction("success", "burst", "Video plan ready!");
      App.toast("Video plan ready! Check out the hook and shots!", "success");
      await loadProjects();
      loadContinuity();
    } else {
      App.toast("Could not build a plan right now. Try again!", "warn");
    }
  }

  async function createNewVideo(shouldPlan) {
    const titleEl = document.getElementById("newVideoTitle");
    const topicEl = document.getElementById("newVideoTopic");
    const title = String((titleEl && titleEl.value) || "").trim();
    const topic = String((topicEl && topicEl.value) || "").trim();

    if (!title) {
      App.toast("Give your video idea a fun title first!", "warn");
      return;
    }

    const res = await App.api("/api/aux/youtube/projects", {
      method: "POST",
      body: { title, topic: topic || title, status: "idea" },
    });

    if (res.ok && res.data && res.data.project) {
      if (titleEl) titleEl.value = "";
      if (topicEl) topicEl.value = "";
      closeYtTool();
      App.toast("New video idea added!", "success");
      await loadProjects();
      if (shouldPlan) {
        await runPlanForProject(res.data.project, null);
      }
    } else {
      App.toast("Could not save that video idea right now.", "error");
    }
  }

  function bindEvents() {
    const newBtn = document.getElementById("newVideoBtn");
    const closeBtn = document.getElementById("closeNewVideoBtn");
    const newForm = document.getElementById("newVideoForm");
    const savePlanBtn = document.getElementById("saveAndPlanBtn");
    const closeToolBtn = document.getElementById("closeYtToolBtn");

    if (newBtn) {
      newBtn.addEventListener("click", () => {
        openYtTool("newVideoForm", { forceOpen: true });
        const inp = document.getElementById("newVideoTitle");
        if (inp) inp.focus();
      });
    }
    if (closeBtn) {
      closeBtn.addEventListener("click", () => closeYtTool());
    }
    if (closeToolBtn) {
      closeToolBtn.addEventListener("click", () => closeYtTool());
    }
    document.querySelectorAll("[data-yt-tool]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const tid = btn.getAttribute("data-yt-tool") || "";
        openYtTool(tid);
        if (tid === "newVideoForm" && ytState.activeYtTool === "newVideoForm") {
          const inp = document.getElementById("newVideoTitle");
          if (inp) inp.focus();
        }
      });
    });
    syncYtToolsUi();
    if (newForm) {
      newForm.addEventListener("submit", (e) => {
        e.preventDefault();
        createNewVideo(false);
      });
    }
    if (savePlanBtn) {
      savePlanBtn.addEventListener("click", () => createNewVideo(true));
    }

    const stylePills = document.getElementById("thumbStylePills");
    if (stylePills) {
      stylePills.addEventListener("click", (e) => {
        const pill = e.target.closest(".style-pill");
        if (pill) selectThumbStyle(pill.getAttribute("data-style"));
      });
    }

    const thumbForm = document.getElementById("thumbForm");
    if (thumbForm) thumbForm.addEventListener("submit", handleMakeThumbnail);

    // Visualizer Studio controls
    const vizModePills = document.getElementById("vizModePills");
    if (vizModePills) {
      vizModePills.addEventListener("click", (e) => {
        const pill = e.target.closest("[data-viz-mode]");
        if (!pill) return;
        ytState.vizMode = pill.getAttribute("data-viz-mode") === "wave" ? "wave" : "bars";
        updateVizPreviewFrame();
      });
    }

    const vizAspectPills = document.getElementById("vizPreviewAspectPills");
    if (vizAspectPills) {
      vizAspectPills.addEventListener("click", (e) => {
        const pill = e.target.closest("[data-viz-aspect]");
        if (!pill) return;
        ytState.vizAspect = pill.getAttribute("data-viz-aspect") === "9:16" ? "9:16" : "16:9";
        updateVizPreviewFrame();
      });
    }

    const vizCoverSel = document.getElementById("vizCoverSelect");
    if (vizCoverSel) vizCoverSel.addEventListener("change", updateVizPreviewFrame);

    const make16Btn = document.getElementById("makeViz16x9Btn");
    if (make16Btn) make16Btn.addEventListener("click", () => startVisualizer("16:9"));
    const make9Btn = document.getElementById("makeViz9x16Btn");
    if (make9Btn) make9Btn.addEventListener("click", () => startVisualizer("9:16"));

    const refreshContBtn = document.getElementById("refreshContinuityBtn");
    if (refreshContBtn) refreshContBtn.addEventListener("click", loadContinuity);

    const pinForm = document.getElementById("pinIdeaForm");
    if (pinForm) pinForm.addEventListener("submit", handlePinIdea);

    // R4-E + R9-C Canvas-2D Thumbnail Text Stamp controls
    const stampSel = document.getElementById("stampCoverSelect");
    if (stampSel) {
      stampSel.addEventListener("change", () => {
        ytState.explicitStampSelection = stampSel.value || "";
        loadStampCoverImage();
      });
    }

    const stampTxt = document.getElementById("stampTextInput");
    if (stampTxt) stampTxt.addEventListener("input", () => drawStampCanvas());

    const guideCheck = document.getElementById("stampShowGuideCheck");
    if (guideCheck) {
      guideCheck.addEventListener("change", () => {
        ytState.stampShowGuide = Boolean(guideCheck.checked);
        drawStampCanvas();
      });
    }

    const layoutPills = document.getElementById("stampLayoutPills");
    if (layoutPills) {
      layoutPills.addEventListener("click", (e) => {
        const pill = e.target.closest("[data-stamp-layout]");
        if (!pill) return;
        const val = pill.getAttribute("data-stamp-layout") || "bottom_left_safe";
        const valid = ["bottom_left_safe", "top_banner", "bottom_banner", "top_left"];
        ytState.stampLayout = valid.indexOf(val) !== -1 ? val : "bottom_left_safe";
        layoutPills.querySelectorAll("[data-stamp-layout]").forEach((p) => {
          const active = p.getAttribute("data-stamp-layout") === ytState.stampLayout;
          p.classList.toggle("is-selected", active);
          p.setAttribute("aria-checked", active ? "true" : "false");
        });
        drawStampCanvas();
      });
    }

    const colorPills = document.getElementById("stampColorPills");
    if (colorPills) {
      colorPills.addEventListener("click", (e) => {
        const pill = e.target.closest("[data-stamp-color]");
        if (!pill) return;
        const c = pill.getAttribute("data-stamp-color") || "teal";
        ytState.stampColor = STAMP_COLORS[c] ? c : "teal";
        colorPills.querySelectorAll("[data-stamp-color]").forEach((p) => {
          const active = p.getAttribute("data-stamp-color") === ytState.stampColor;
          p.classList.toggle("is-selected", active);
          p.setAttribute("aria-checked", active ? "true" : "false");
        });
        drawStampCanvas();
      });
    }

    const saveStampBtn = document.getElementById("saveStampThumbBtn");
    if (saveStampBtn) saveStampBtn.addEventListener("click", handleSaveStampThumb);

    // R8-D Thumbnail Mobile-Feed A/B Preview controls
    const abSelA = document.getElementById("abThumbASelect");
    const abSelB = document.getElementById("abThumbBSelect");
    const abTitle = document.getElementById("abTitleInput");
    const abToggle = document.getElementById("abMobileToggle");
    if (abSelA) abSelA.addEventListener("change", renderAbPreview);
    if (abSelB) abSelB.addEventListener("change", renderAbPreview);
    if (abTitle) abTitle.addEventListener("input", renderAbPreview);
    if (abToggle) {
      abToggle.addEventListener("click", (e) => {
        const btn = e.target.closest("[data-ab-slot]");
        if (!btn) return;
        ytState.abActiveSlot = btn.getAttribute("data-ab-slot") === "B" ? "B" : "A";
        renderAbPreview();
      });
    }

    const list = document.getElementById("ytProjectsList");
    if (list) {
      list.addEventListener("click", async (e) => {
        const detailsBtn = e.target.closest("[data-proj-details]");
        if (detailsBtn) {
          const pid = detailsBtn.getAttribute("data-proj-details") || "";
          ytState.projectDetailsOpen[pid] = !ytState.projectDetailsOpen[pid];
          const panel = Array.from(list.querySelectorAll("[data-proj-details-panel]")).find(
            (el) => el.getAttribute("data-proj-details-panel") === pid
          );
          if (panel) panel.classList.toggle("hidden", !ytState.projectDetailsOpen[pid]);
          detailsBtn.setAttribute("aria-expanded", ytState.projectDetailsOpen[pid] ? "true" : "false");
          detailsBtn.textContent = ytState.projectDetailsOpen[pid] ? "Hide Details" : "Details";
          return;
        }

        const finishBtn = e.target.closest("[data-finish-video]");
        if (finishBtn) {
          const pid = finishBtn.getAttribute("data-finish-video") || "";
          const proj = App.state.projects.find((p) => p.id === pid);
          if (proj) handleFinishThisVideo(proj);
          return;
        }

        const dropBtn = e.target.closest("[data-drop-kit]");
        if (dropBtn) {
          startDropKit(dropBtn.getAttribute("data-drop-kit") || "");
          return;
        }

        const stageBtn = e.target.closest("[data-proj-stage]");
        if (stageBtn) {
          const id = stageBtn.getAttribute("data-proj-stage");
          const val = stageBtn.getAttribute("data-stage-val");
          const res = await App.api("/api/aux/youtube/projects/" + encodeURIComponent(id), {
            method: "PATCH",
            body: { status: val },
          });
          if (res.ok) {
            App.toast("Moved video to " + val + "!", "success");
            loadProjects();
          }
          return;
        }

        const planBtn = e.target.closest("[data-plan-proj]");
        if (planBtn) {
          const id = planBtn.getAttribute("data-plan-proj");
          const proj = App.state.projects.find((p) => p.id === id);
          if (proj) runPlanForProject(proj, planBtn);
          return;
        }

        const useTitleBtn = e.target.closest("[data-use-title]");
        if (useTitleBtn) {
          const id = useTitleBtn.getAttribute("data-use-title");
          const val = useTitleBtn.getAttribute("data-title-val");
          const res = await App.api("/api/aux/youtube/projects/" + encodeURIComponent(id), {
            method: "PATCH",
            body: { title: val },
          });
          if (res.ok) {
            App.toast("Title updated!", "success");
            loadProjects();
          }
          return;
        }

        const planThumbBtn = e.target.closest("[data-plan-thumb]");
        if (planThumbBtn) {
          const id = planThumbBtn.getAttribute("data-plan-thumb");
          const plan = ytState.lastPlans[id];
          const proj = App.state.projects.find((p) => p.id === id);
          if (plan) {
            prefillThumbnail({
              prompt: plan.thumbnail_prompt || "",
              title: (proj ? proj.title : "") + " Thumbnail",
              project_id: id,
            });
          }
          return;
        }

        const planMusicBtn = e.target.closest("[data-plan-music]");
        if (planMusicBtn) {
          const id = planMusicBtn.getAttribute("data-plan-music");
          const plan = ytState.lastPlans[id];
          const proj = App.state.projects.find((p) => p.id === id);
          if (plan && App.modules.studio && App.modules.studio.prefillComposer) {
            App.setTab("studio");
            App.modules.studio.prefillComposer({
              sounds_like: plan.music_vibe || "Chiptune Boss",
              about: (proj && (proj.topic || proj.title)) || "my YouTube video",
              title: (proj && proj.title) ? proj.title + " Theme" : "",
            });
          }
          return;
        }

        const linkApplyBtn = e.target.closest("[data-link-apply]");
        if (linkApplyBtn) {
          const projId = linkApplyBtn.getAttribute("data-link-apply");
          const picker = Array.from(list.querySelectorAll("[data-link-picker]")).find(
            (el) => el.getAttribute("data-link-picker") === projId
          );
          const itemId = picker ? picker.value : "";
          if (!itemId) {
            App.toast("Pick a song or thumbnail first!", "warn");
            return;
          }
          const res = await App.api("/api/aux/vault/" + encodeURIComponent(itemId), {
            method: "PATCH",
            body: { project_id: projId },
          });
          if (res.ok) {
            App.toast("Linked to video!", "success");
            if (App.modules.studio && App.modules.studio.loadVault) {
              await App.modules.studio.loadVault();
            }
            loadProjects();
          }
          return;
        }

        const unlinkBtn = e.target.closest("[data-unlink-item]");
        if (unlinkBtn) {
          const itemId = unlinkBtn.getAttribute("data-unlink-item");
          const res = await App.api("/api/aux/vault/" + encodeURIComponent(itemId), {
            method: "PATCH",
            body: { project_id: null },
          });
          if (res.ok) {
            App.toast("Unlinked from video.", "info");
            if (App.modules.studio && App.modules.studio.loadVault) {
              await App.modules.studio.loadVault();
            }
            loadProjects();
          }
          return;
        }

        const delBtn = e.target.closest("[data-delete-proj]");
        if (delBtn) {
          const id = delBtn.getAttribute("data-delete-proj") || "";
          if (ytState.deleteArmedId !== id) {
            ytState.deleteArmedId = id;
            window.clearTimeout(ytState.deleteArmTimer);
            ytState.deleteArmTimer = window.setTimeout(() => {
              ytState.deleteArmedId = "";
              loadProjects();
            }, 4500);
            loadProjects();
            return;
          }
          ytState.deleteArmedId = "";
          const res = await App.api("/api/aux/youtube/projects/" + encodeURIComponent(id), {
            method: "DELETE",
          });
          if (res.ok) {
            App.toast("Video project removed.", "info");
            loadProjects();
          }
        }
      });
    }
  }

  App.modules.youtube = {
    init: bindEvents,
    onUnlock() {
      loadOauthStatus();
      loadProjects();
      loadContinuity();
      syncVisualizerSelects();
      resumeActiveYoutubeJobs();
    },
    onLock() {
      window.clearTimeout(ytState.oauth.disconnectTimer);
      ytState.oauth.loaded = false;
      ytState.oauth.configured = false;
      ytState.oauth.connected = false;
      ytState.oauth.allow_public = false;
      ytState.oauth.channel_title = null;
      ytState.oauth.channel_handle = null;
      ytState.oauth.last_upload = null;
      ytState.oauth.setupOpen = false;
      ytState.oauth.disconnectArmed = false;
      ytState.oauth.busy = false;
      ytState.oauth.uploadOpen = {};
      ytState.oauth.uploadBusy = {};
      ytState.oauth.uploadResult = {};
      ytState.oauth.uploadDraft = {};
      ytState.feedPreviewOpen = {};
      ytState.feedPreviewMode = {};
      renderOauthCard();
    },
    loadOauthStatus,
    renderOauthCard,
    getOauthState() {
      return ytState.oauth;
    },
    loadProjects,
    loadContinuity,
    syncVisualizerSelects,
    openVisualizerForSong,
    openYtTool,
    closeYtTool,
    prefillThumbnail,
    openAndPlan,
    parseChapterTime,
    formatChapterTime,
    formatChaptersText,
    validateChapters,
    parseValidatedHashtags,
    buildYoutubeDescription,
    buildPasteReadyYoutubeText,
    computeDropKitReadiness,
    getNextDropKitStep,
    handleFinishThisVideo,
    isVaultItemActive,
    isActiveAudioItem,
    isYoutubeThumbnailItem,
    isUnstampedCover,
    sanitizeFilenameStem,
    computeDropKitPreviewFiles,
    openStampCoverForItem,
  };
})();
